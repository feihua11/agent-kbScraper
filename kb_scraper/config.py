"""配置管理"""
import yaml
import logging
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = {
    'connector': {
        'base_path': 'samples/sample_docs'
    },
    'pipeline': {
        'chunk_size': 1000,
        'chunk_overlap': 200
    },
    'store': {
        'db_path': 'kb_scraper.db',
        'jsonl_path': 'knowledge_units.jsonl'
    },
    'llm': {
        'provider': 'demo'
    }
}


def load_config(config_path: str = "config.yaml") -> Dict[str, Any]:
    """
    加载配置文件
    
    Args:
        config_path: 配置文件路径
        
    Returns:
        配置字典
    """
    config_file = Path(config_path)
    
    if not config_file.exists():
        logger.warning(f"配置文件不存在: {config_path}，使用默认配置")
        return DEFAULT_CONFIG.copy()
    
    try:
        with open(config_file, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}
        
        # 合并默认配置
        merged_config = DEFAULT_CONFIG.copy()
        merged_config.update(config)
        
        logger.info(f"加载配置文件: {config_path}")
        return merged_config
    except Exception as e:
        logger.error(f"加载配置文件失败: {e}，使用默认配置")
        return DEFAULT_CONFIG.copy()

