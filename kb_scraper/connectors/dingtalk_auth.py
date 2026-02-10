"""钉钉 OAuth2 认证模块：获取和管理 accessToken"""
import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Optional, Dict, Any
from datetime import datetime, timedelta
import requests

logger = logging.getLogger(__name__)


class DingTalkAuth:
    """
    钉钉 OAuth2 认证管理器
    
    功能：
    - 通过 OAuth2 client_credentials 获取应用 accessToken
    - 缓存 accessToken（含 expires_in，默认 7200s）
    - 过期自动刷新
    - 支持 SQLite 或本地文件缓存
    """

    def __init__(
        self,
        corp_id: str,
        client_id: str,
        client_secret: str,
        base_url: str = "https://oapi.dingtalk.com",
        cache_type: str = "sqlite",
        cache_path: str = ".dingtalk_token_cache.db",
    ):
        """
        初始化钉钉认证管理器

        Args:
            corp_id: 企业 ID（corpId）
            client_id: 应用 Client ID
            client_secret: 应用 Client Secret
            base_url: API 基础 URL
            cache_type: 缓存类型（sqlite 或 file）
            cache_path: 缓存路径（SQLite 数据库文件或 JSON 文件）
        """
        self.corp_id = corp_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.base_url = base_url.rstrip("/")
        self.cache_type = cache_type
        self.cache_path = Path(cache_path)

        self._token: Optional[str] = None
        self._expires_at: Optional[datetime] = None

    def get_access_token(self, force_refresh: bool = False) -> str:
        """
        获取 accessToken（自动处理缓存和刷新）

        Args:
            force_refresh: 是否强制刷新

        Returns:
            accessToken 字符串
        """
        # 如果已有有效 token 且不强制刷新，直接返回
        if not force_refresh and self._token and self._expires_at:
            if datetime.utcnow() < self._expires_at - timedelta(seconds=300):  # 提前 5 分钟刷新
                return self._token

        # 尝试从缓存加载
        if not force_refresh:
            cached_token = self._load_token_from_cache()
            if cached_token:
                token, expires_at = cached_token
                if datetime.utcnow() < expires_at - timedelta(seconds=300):
                    self._token = token
                    self._expires_at = expires_at
                    logger.debug("从缓存加载 accessToken")
                    return token

        # 获取新 token
        logger.info("获取新的 accessToken")
        token_data = self._fetch_access_token()
        access_token = token_data.get("accessToken") or token_data.get("access_token")
        expires_in = token_data.get("expiresIn") or token_data.get("expires_in", 7200)

        if not access_token:
            raise ValueError(f"获取 accessToken 失败: {token_data}")

        # 保存到内存和缓存
        self._token = access_token
        self._expires_at = datetime.utcnow() + timedelta(seconds=expires_in)
        self._save_token_to_cache(access_token, self._expires_at)

        logger.info(f"成功获取 accessToken，有效期: {expires_in} 秒")
        return access_token

    def _fetch_access_token(self) -> Dict[str, Any]:
        """
        从钉钉 API 获取 accessToken

        Returns:
            Token 响应数据
        """
        url = f"{self.base_url}/v1.0/oauth2/{self.corp_id}/token"
        payload = {
            "clientId": self.client_id,
            "clientSecret": self.client_secret,
            "grantType": "client_credentials",
        }

        try:
            response = requests.post(
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=30,
            )
            response.raise_for_status()
            result = response.json()

            # 检查错误码
            if result.get("errcode") != 0:
                errcode = result.get("errcode")
                errmsg = result.get("errmsg", "未知错误")
                logger.error(f"钉钉 OAuth2 API 错误: errcode={errcode}, errmsg={errmsg}")
                raise ValueError(f"钉钉 OAuth2 API 错误: errcode={errcode}, errmsg={errmsg}")

            return result
        except requests.RequestException as e:
            status_code = e.response.status_code if hasattr(e, 'response') and e.response else None
            logger.error(f"获取 accessToken 请求失败: {type(e).__name__}, HTTP 状态码: {status_code}")
            # 不输出 client_secret
            raise
        except Exception as e:
            logger.error(f"获取 accessToken 失败: {type(e).__name__}: {str(e)}")
            raise

    def _load_token_from_cache(self) -> Optional[tuple[str, datetime]]:
        """从缓存加载 token"""
        try:
            if self.cache_type == "sqlite":
                return self._load_from_sqlite()
            else:
                return self._load_from_file()
        except Exception as e:
            logger.warning(f"从缓存加载 token 失败: {e}")
            return None

    def _save_token_to_cache(self, token: str, expires_at: datetime):
        """保存 token 到缓存"""
        try:
            if self.cache_type == "sqlite":
                self._save_to_sqlite(token, expires_at)
            else:
                self._save_to_file(token, expires_at)
        except Exception as e:
            logger.warning(f"保存 token 到缓存失败: {e}")

    def _load_from_sqlite(self) -> Optional[tuple[str, datetime]]:
        """从 SQLite 加载 token"""
        if not self.cache_path.exists():
            return None

        try:
            conn = sqlite3.connect(self.cache_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT token, expires_at FROM dingtalk_token_cache 
                WHERE client_id = ? ORDER BY created_at DESC LIMIT 1
                """,
                (self.client_id,),
            )
            row = cursor.fetchone()
            conn.close()

            if row:
                token, expires_at_str = row
                expires_at = datetime.fromisoformat(expires_at_str)
                return (token, expires_at)
        except Exception as e:
            logger.debug(f"从 SQLite 加载 token 失败: {e}")

        return None

    def _save_to_sqlite(self, token: str, expires_at: datetime):
        """保存 token 到 SQLite"""
        # 确保目录存在
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(self.cache_path)
        cursor = conn.cursor()

        # 创建表
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS dingtalk_token_cache (
                client_id TEXT,
                token TEXT,
                expires_at TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (client_id, created_at)
            )
            """
        )

        # 插入新记录
        cursor.execute(
            """
            INSERT INTO dingtalk_token_cache (client_id, token, expires_at)
            VALUES (?, ?, ?)
            """,
            (self.client_id, token, expires_at.isoformat()),
        )

        # 清理旧记录（只保留最近 10 条）
        cursor.execute(
            """
            DELETE FROM dingtalk_token_cache 
            WHERE client_id = ? 
            AND created_at NOT IN (
                SELECT created_at FROM dingtalk_token_cache 
                WHERE client_id = ? 
                ORDER BY created_at DESC LIMIT 10
            )
            """,
            (self.client_id, self.client_id),
        )

        conn.commit()
        conn.close()

    def _load_from_file(self) -> Optional[tuple[str, datetime]]:
        """从文件加载 token"""
        if not self.cache_path.exists():
            return None

        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if data.get("client_id") == self.client_id:
                    token = data.get("token")
                    expires_at = datetime.fromisoformat(data.get("expires_at"))
                    return (token, expires_at)
        except Exception as e:
            logger.debug(f"从文件加载 token 失败: {e}")

        return None

    def _save_to_file(self, token: str, expires_at: datetime):
        """保存 token 到文件"""
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "client_id": self.client_id,
            "token": token,
            "expires_at": expires_at.isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
        }

        with open(self.cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

