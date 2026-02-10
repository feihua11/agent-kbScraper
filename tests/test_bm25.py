"""BM25 存储测试"""
import unittest
from unittest.mock import Mock, patch, MagicMock
from kb_scraper.store.bm25_store import Bm25Doc, Bm25Store


class TestBm25Doc(unittest.TestCase):
    """Bm25Doc 测试"""
    
    def test_build_id_stability(self):
        """测试 ID 生成稳定性：相同 raw_id/unit_id/question -> 同 id"""
        raw_id = "test_raw_1"
        unit_id = "test_unit_1"
        question = "什么是 Python？"
        
        id1 = Bm25Doc.build_id(raw_id, unit_id, question)
        id2 = Bm25Doc.build_id(raw_id, unit_id, question)
        
        self.assertEqual(id1, id2, "相同输入应生成相同的 ID")
    
    def test_build_id_different_content(self):
        """测试 ID 对不同内容生成不同 ID"""
        raw_id = "test_raw_1"
        unit_id = "test_unit_1"
        
        id1 = Bm25Doc.build_id(raw_id, unit_id, "问题1")
        id2 = Bm25Doc.build_id(raw_id, unit_id, "问题2")
        
        self.assertNotEqual(id1, id2, "不同内容应生成不同的 ID")
    
    def test_entities_text_flattening(self):
        """测试 entities_text 展平正确（包含 entities.name/aliases）"""
        doc = Bm25Doc(
            id="test_id",
            raw_id="test_raw",
            unit_id="test_unit",
            source_type="test",
            q_text="测试问题",
            entities=[
                {"name": "Python", "aliases": ["py", "python3"]},
                {"name": "Java", "aliases": ["java8"]},
            ],
        )
        
        es_doc = doc.to_es_doc()
        entities_text = es_doc.get("entities_text", "")
        
        self.assertIn("Python", entities_text)
        self.assertIn("py", entities_text)
        self.assertIn("python3", entities_text)
        self.assertIn("Java", entities_text)
        self.assertIn("java8", entities_text)
    
    def test_to_es_doc_structure(self):
        """测试 bulk payload 结构正确"""
        doc = Bm25Doc(
            id="test_id",
            raw_id="test_raw",
            unit_id="test_unit",
            source_type="test",
            q_text="测试问题",
            title="测试标题",
            tags=["tag1", "tag2"],
            entities=[{"name": "Entity1"}],
            updated_at="2024-01-01T00:00:00",
            source_url="https://example.com",
            answer_summary="答案摘要",
            acl={"dept": ["dept1"], "users": ["user1"]},
        )
        
        es_doc = doc.to_es_doc()
        
        # 检查必需字段
        self.assertEqual(es_doc["id"], "test_id")
        self.assertEqual(es_doc["raw_id"], "test_raw")
        self.assertEqual(es_doc["unit_id"], "test_unit")
        self.assertEqual(es_doc["source_type"], "test")
        self.assertEqual(es_doc["q_text"], "测试问题")
        self.assertEqual(es_doc["title"], "测试标题")
        self.assertEqual(es_doc["tags"], ["tag1", "tag2"])
        self.assertEqual(es_doc["acl_depts"], ["dept1"])
        self.assertEqual(es_doc["acl_users"], ["user1"])
        self.assertIn("entities_text", es_doc)


class TestBm25Store(unittest.TestCase):
    """Bm25Store 测试（使用 mock）"""
    
    @patch('kb_scraper.store.bm25_store.requests.request')
    def test_ping_success(self, mock_request):
        """测试 ping 成功"""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"version": {"number": "7.0.0"}}
        mock_request.return_value = mock_response
        
        cfg = {
            "engine": "opensearch",
            "base_url": "http://127.0.0.1:9200",
        }
        store = Bm25Store(cfg)
        
        self.assertTrue(store.ping())
    
    @patch('kb_scraper.store.bm25_store.requests.request')
    def test_ensure_index_with_ik(self, mock_request):
        """测试创建索引（使用 IK 分词）"""
        import requests
        def side_effect(*args, **kwargs):
            method = kwargs.get('method')
            url = kwargs.get('url', '')
            # ping GET /
            if method == 'GET' and url.rstrip('/').endswith('9200'):
                ok = Mock()
                ok.status_code = 200
                ok.raise_for_status.return_value = None
                ok.json.return_value = {"version": {"number": "2.0.0"}}
                return ok
            # HEAD index -> 404 (not exists)
            if method == 'HEAD':
                not_found = Mock()
                not_found.status_code = 404
                not_found.text = "not found"
                err = requests.HTTPError("404")
                err.response = not_found
                raise err
            # PUT index -> created
            if method == 'PUT':
                created = Mock()
                created.status_code = 200
                created.raise_for_status.return_value = None
                created.json.return_value = {"acknowledged": True}
                return created
            # default
            other = Mock()
            other.status_code = 200
            other.raise_for_status.return_value = None
            other.json.return_value = {}
            return other

        mock_request.side_effect = side_effect
        
        cfg = {
            "engine": "opensearch",
            "base_url": "http://127.0.0.1:9200",
            "index": "test_index",
            "analyzer": "ik_smart",
        }
        
        store = Bm25Store(cfg)
        result = store.ensure_index()
        
        self.assertTrue(result)
        # 验证 PUT 请求被调用
        put_calls = [call for call in mock_request.call_args_list if call[1].get('method') == 'PUT']
        self.assertGreater(len(put_calls), 0)


if __name__ == '__main__':
    unittest.main()

