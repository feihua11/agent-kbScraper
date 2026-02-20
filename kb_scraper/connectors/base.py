"""连接器基类"""
from abc import ABC, abstractmethod
from typing import List, Iterator

from ..models import RawItem


class Connector(ABC):
    """连接器基类，用于从各种数据源获取数据"""

    @abstractmethod
    def fetch(self, limit: int = None) -> Iterator[RawItem]:
        """
        获取原始数据项
        
        Args:
            limit: 限制获取数量，None 表示不限制
            
        Yields:
            RawItem: 原始数据项
        """
        pass






























