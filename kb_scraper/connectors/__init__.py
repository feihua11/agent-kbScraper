"""连接器模块"""
from .base import Connector
from .demo import DemoConnector
from .dingtalk import DingTalkConnector

__all__ = ['Connector', 'DemoConnector', 'DingTalkConnector']

