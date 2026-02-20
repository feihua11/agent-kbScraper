"""钉钉文档连接器单元测试"""
import unittest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime

from kb_scraper.connectors.dingtalk import DingTalkConnector
from kb_scraper.models import RawItem


class TestDingTalkConnector(unittest.TestCase):
    """钉钉文档连接器测试"""
    
    def setUp(self):
        """测试前准备"""
        self.connector = DingTalkConnector(
            base_url='https://oapi.dingtalk.com',
            token='test_token',
            space_id='test_space',
            page_size=10
        )
    
    def test_parse_document_basic(self):
        """测试基本文档解析"""
        # 模拟 API 响应
        doc_data = {
            'id': 'doc_123',
            'title': '测试文档',
            'url': 'https://dingtalk.com/doc/doc_123',
            'updated_at': '2024-01-01T10:00:00Z',
            'content': '# 测试标题\n\n这是测试内容。',
            'format': 'markdown'
        }
        
        item = self.connector._parse_document(doc_data)
        
        # 验证字段
        self.assertEqual(item.id, 'doc_123')
        self.assertEqual(item.title, '测试文档')
        self.assertEqual(item.url, 'https://dingtalk.com/doc/doc_123')
        self.assertIsInstance(item.updated_at, datetime)
        self.assertIn('测试标题', item.content)
        self.assertEqual(item.metadata['source'], 'dingtalk')
        self.assertEqual(item.metadata['document_id'], 'doc_123')
    
    def test_parse_document_without_id(self):
        """测试没有 ID 的文档（应生成 hash ID）"""
        doc_data = {
            'title': '无 ID 文档',
            'url': 'https://dingtalk.com/doc/unknown',
            'content': '内容'
        }
        
        item = self.connector._parse_document(doc_data)
        
        # 应该生成一个 hash ID
        self.assertIsNotNone(item.id)
        self.assertEqual(len(item.id), 32)  # MD5 hash 长度
    
    def test_parse_document_content_cleaning(self):
        """测试内容清洗"""
        # 包含多余空行的 Markdown
        doc_data = {
            'id': 'doc_456',
            'title': '需要清洗的文档',
            'content': '# 标题\n\n\n\n\n内容\n\n\n',
            'format': 'markdown'
        }
        
        item = self.connector._parse_document(doc_data)
        
        # 验证多余空行被去除
        self.assertNotIn('\n\n\n\n', item.content)
        # 但保留必要的空行
        self.assertIn('\n\n', item.content)
    
    def test_parse_document_richtext_cleaning(self):
        """测试富文本清洗"""
        doc_data = {
            'id': 'doc_789',
            'title': '富文本文档',
            'content': '<p>这是<strong>富文本</strong>内容</p>',
            'format': 'richtext'
        }
        
        item = self.connector._parse_document(doc_data)
        
        # 验证 HTML 标签被去除
        self.assertNotIn('<p>', item.content)
        self.assertNotIn('<strong>', item.content)
        self.assertNotIn('</strong>', item.content)
        self.assertNotIn('</p>', item.content)
        # 但保留文本内容
        self.assertIn('富文本', item.content)
    
    @patch('kb_scraper.connectors.dingtalk.DingTalkConnector._make_request')
    def test_fetch_single_page(self, mock_request):
        """测试单页获取"""
        # 模拟 API 响应
        mock_request.return_value = {
            'items': [
                {
                    'id': 'doc_1',
                    'title': '文档1',
                    'url': 'https://dingtalk.com/doc/doc_1',
                    'updated_at': '2024-01-01T10:00:00Z',
                    'content': '内容1',
                    'format': 'markdown'
                },
                {
                    'id': 'doc_2',
                    'title': '文档2',
                    'url': 'https://dingtalk.com/doc/doc_2',
                    'updated_at': '2024-01-01T11:00:00Z',
                    'content': '内容2',
                    'format': 'markdown'
                }
            ]
        }
        
        items = list(self.connector.fetch(limit=2))
        
        # 验证
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].id, 'doc_1')
        self.assertEqual(items[1].id, 'doc_2')
        mock_request.assert_called_once()
    
    @patch('kb_scraper.connectors.dingtalk.DingTalkConnector._make_request')
    def test_fetch_pagination(self, mock_request):
        """测试分页获取"""
        # 第一页
        mock_request.side_effect = [
            {
                'items': [
                    {
                        'id': 'doc_1',
                        'title': '文档1',
                        'content': '内容1',
                        'format': 'markdown'
                    }
                ],
                'next_page_token': 'token_123'
            },
            {
                'items': [
                    {
                        'id': 'doc_2',
                        'title': '文档2',
                        'content': '内容2',
                        'format': 'markdown'
                    }
                ]
            }
        ]
        
        items = list(self.connector.fetch(limit=2))
        
        # 验证
        self.assertEqual(len(items), 2)
        self.assertEqual(mock_request.call_count, 2)
    
    @patch('kb_scraper.connectors.dingtalk.DingTalkConnector._make_request')
    def test_fetch_with_content_fetch(self, mock_request):
        """测试需要单独获取内容的文档"""
        # 第一次调用：列表接口
        # 第二次调用：内容接口
        mock_request.side_effect = [
            {
                'items': [
                    {
                        'id': 'doc_1',
                        'title': '文档1',
                        'url': 'https://dingtalk.com/doc/doc_1',
                        'updated_at': '2024-01-01T10:00:00Z',
                        'format': 'markdown'
                        # 注意：没有 content 字段
                    }
                ]
            },
            {
                'content': '# 文档内容\n\n这是从内容接口获取的内容。'
            }
        ]
        
        items = list(self.connector.fetch(limit=1))
        
        # 验证
        self.assertEqual(len(items), 1)
        self.assertIn('文档内容', items[0].content)
        self.assertEqual(mock_request.call_count, 2)  # 列表 + 内容
    
    def test_parse_document_timestamp_formats(self):
        """测试不同时间戳格式解析"""
        test_cases = [
            ('2024-01-01T10:00:00Z', datetime),
            ('2024-01-01T10:00:00+08:00', datetime),
            (str(int(datetime.now().timestamp() * 1000)), datetime),  # 毫秒时间戳
        ]
        
        for timestamp, expected_type in test_cases:
            with self.subTest(timestamp=timestamp):
                doc_data = {
                    'id': 'doc_test',
                    'title': '测试',
                    'updated_at': timestamp,
                    'content': '内容',
                    'format': 'markdown'
                }
                
                item = self.connector._parse_document(doc_data)
                self.assertIsInstance(item.updated_at, expected_type)


if __name__ == '__main__':
    unittest.main()






























