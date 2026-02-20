"""
会话记忆服务：Window Memory + Summary Memory
"""
import json
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

try:
    from .models import ConversationDB, get_db_instance
except ImportError:
    from models import ConversationDB, get_db_instance
from kb_scraper.config import load_config
from kb_scraper.llm.openai_compat import OpenAICompatLLMClient

logger = logging.getLogger(__name__)


class MemoryService:
    """会话记忆服务"""
    
    def __init__(self, db: ConversationDB):
        self.db = db
        self.config = load_config()
        
        # 从配置读取记忆相关参数
        memory_cfg = self.config.get("memory", {}) or {}
        self.window_size = memory_cfg.get("window_size", 16)  # 最近N条消息
        self.summary_threshold = memory_cfg.get("summary_threshold", 30)  # 消息数阈值
        self.summary_interval = memory_cfg.get("summary_interval", 10)  # 每N条更新一次
        self.enable_summary = memory_cfg.get("enable_summary", True)
        
        # 初始化 LLM 客户端用于生成摘要
        llm_cfg = self.config.get("llm", {}) or {}
        openai_cfg = llm_cfg.get("openai_compat", {}) or {}
        if openai_cfg.get("api_key"):
            try:
                self.llm_client = OpenAICompatLLMClient(
                    base_url=openai_cfg.get("base_url", "https://api.openai.com"),
                    api_key=openai_cfg.get("api_key", ""),
                    model=openai_cfg.get("model", "gpt-4o-mini"),
                    timeout=int(openai_cfg.get("timeout", 30)),
                    max_retries=int(openai_cfg.get("max_retries", 2))
                )
            except Exception as e:
                logger.warning(f"初始化 LLM 客户端失败，摘要功能可能不可用: {e}")
                self.llm_client = None
        else:
            self.llm_client = None
            logger.warning("LLM API Key 未配置，摘要功能不可用")
    
    def load_memory(self, session_id: str, user_id: str) -> Dict[str, Any]:
        """
        加载会话记忆
        
        返回：
        {
            "summary": "...",  # 会话摘要
            "recent_messages": [...],  # 最近N条消息
            "user_memory": {...}  # 用户偏好
        }
        """
        # 1. 获取会话摘要
        session = self.db.get_session(session_id, user_id)
        summary = session["summary"] if session else None
        
        # 2. 获取最近消息（window memory）
        recent_messages = self.db.get_recent_messages(session_id, user_id, self.window_size)
        # 转换为标准格式
        window_messages = [
            {
                "role": msg["role"],
                "content": msg["content"]
            }
            for msg in recent_messages
        ]
        
        # 3. 获取用户记忆
        user_memory = self.db.get_user_memory(user_id)
        
        return {
            "summary": summary,
            "recent_messages": window_messages,
            "user_memory": user_memory
        }
    
    def should_update_summary(self, session_id: str, user_id: str) -> bool:
        """判断是否需要更新摘要"""
        if not self.enable_summary:
            return False
        
        session = self.db.get_session(session_id, user_id)
        if not session:
            return False
        
        message_count = session["message_count"]
        
        # 达到阈值
        if message_count >= self.summary_threshold:
            # 检查是否到了更新间隔
            if message_count % self.summary_interval == 0:
                return True
        
        return False
    
    def update_summary(self, session_id: str, user_id: str) -> Optional[str]:
        """
        生成/更新会话摘要
        
        返回新的摘要，失败返回 None
        """
        if not self.llm_client:
            logger.warning("LLM 客户端未初始化，跳过摘要生成")
            return None
        
        try:
            # 获取所有消息（用于生成摘要）
            all_messages = self.db.list_messages(session_id, user_id, limit=1000)
            
            if len(all_messages) < 5:
                logger.info("消息数量太少，跳过摘要生成")
                return None
            
            # 获取现有摘要
            session = self.db.get_session(session_id, user_id)
            existing_summary = session["summary"] if session else None
            
            # 构建 prompt
            messages_text = "\n".join([
                f"{'用户' if msg['role'] == 'user' else '助手'}: {msg['content'][:200]}"
                for msg in all_messages[-50:]  # 只取最近50条
            ])
            
            prompt = f"""请为以下对话生成一个简洁的摘要。摘要应包含：
1. 用户的主要意图和关注点
2. 已确认的事实和信息
3. 未解决的问题或待办事项

请用中文，控制在200字以内。

{'现有摘要：' + existing_summary if existing_summary else ''}

对话内容：
{messages_text}

请生成新的摘要："""
            
            # 调用 LLM 生成摘要
            response = self.llm_client.chat_completion(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=300
            )
            
            new_summary = response.strip()
            
            # 更新数据库
            self.db.update_session_summary(session_id, user_id, new_summary)
            logger.info(f"会话 {session_id} 摘要已更新")
            
            return new_summary
            
        except Exception as e:
            logger.error(f"生成摘要失败: {e}", exc_info=True)
            return None
    
    def build_context(self, session_id: str, user_id: str, user_info: Dict[str, Any]) -> Dict[str, Any]:
        """
        构建 AgentState.context
        
        返回：
        {
            "session_id": "...",
            "user": {"user_id": "...", "dept": "...", "role": "..."},
            "memory": {
                "summary": "...",
                "recent_messages": [...],
                "user_memory": {...}
            }
        }
        """
        memory = self.load_memory(session_id, user_id)
        
        return {
            "session_id": session_id,
            "user": {
                "user_id": user_info["user_id"],
                "dept": user_info.get("dept"),
                "role": user_info.get("role", "user")
            },
            "memory": memory
        }

