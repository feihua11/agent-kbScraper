"""
认证相关API
"""
import os
import jwt
import bcrypt
import uuid
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
import logging

try:
    from .models import ConversationDB, get_db_instance
except ImportError:
    from models import ConversationDB, get_db_instance

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# JWT 配置
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "your-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7天

security = HTTPBearer(auto_error=False)  # 不自动抛出错误，手动处理


# ========== 请求/响应模型 ==========

class RegisterRequest(BaseModel):
    username: str
    password: str
    dept: Optional[str] = None
    role: str = "user"


class LoginRequest(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    user_id: str
    username: str
    dept: Optional[str] = None
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# ========== 工具函数 ==========

def hash_password(password: str) -> str:
    """使用 bcrypt 加密密码"""
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


def verify_password(password: str, password_hash: str) -> bool:
    """验证密码"""
    return bcrypt.checkpw(password.encode('utf-8'), password_hash.encode('utf-8'))


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """创建 JWT token"""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def get_current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)) -> dict:
    """从 token 获取当前用户"""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少认证凭据",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        token = credentials.credentials
    except Exception as e:
        logger.error(f"获取token失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少认证凭据",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="无效的认证凭据",
                headers={"WWW-Authenticate": "Bearer"},
            )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token 已过期",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.JWTError as e:
        logger.error(f"JWT解析失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的认证凭据",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # 从数据库获取用户信息
    try:
        # 使用全局单例，避免重复初始化
        db = get_db_instance()
        
        user = db.get_user_by_id(user_id)
        if user is None:
            logger.warning(f"用户不存在: {user_id}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="用户不存在",
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"数据库查询失败: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="服务器内部错误",
        )
    
    return {
        "user_id": user["user_id"],
        "username": user["username"],
        "dept": user["dept"],
        "role": user["role"]
    }


# ========== API 端点 ==========

@router.post("/register", response_model=UserResponse)
async def register(request: RegisterRequest):
    """注册新用户（可选，仅管理员可用）"""
    db = get_db_instance()
    
    # 检查用户名是否已存在
    existing = db.get_user_by_username(request.username)
    if existing:
        raise HTTPException(status_code=400, detail="用户名已存在")
    
    # 创建用户
    user_id = f"u_{uuid.uuid4().hex[:16]}"
    password_hash = hash_password(request.password)
    
    success = db.create_user(
        user_id=user_id,
        username=request.username,
        password_hash=password_hash,
        dept=request.dept,
        role=request.role
    )
    
    if not success:
        raise HTTPException(status_code=500, detail="注册失败")
    
    return UserResponse(
        user_id=user_id,
        username=request.username,
        dept=request.dept,
        role=request.role
    )


@router.post("/login", response_model=TokenResponse)
async def login(request: LoginRequest):
    """用户登录"""
    db = get_db_instance()
    
    # 验证用户
    user = db.get_user_by_username(request.username)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    
    if not verify_password(request.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    
    # 更新登录时间
    db.update_user_login(user["user_id"])
    
    # 创建 token
    access_token = create_access_token(data={"sub": user["user_id"]})
    
    return TokenResponse(
        access_token=access_token,
        user=UserResponse(
            user_id=user["user_id"],
            username=user["username"],
            dept=user["dept"],
            role=user["role"]
        )
    )


@router.post("/logout")
async def logout(current_user: dict = Depends(get_current_user)):
    """登出（客户端删除 token 即可）"""
    return {"message": "登出成功"}


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(current_user: dict = Depends(get_current_user)):
    """获取当前用户信息"""
    logger.info(f"获取用户信息: {current_user.get('username')}")
    return UserResponse(**current_user)

