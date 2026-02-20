"""数据模型测试"""
import unittest
from kb_scraper.models import (
    RawItem, Chunk, KnowledgeUnit,
    build_unit_id, normalize_text
)
from datetime import datetime


class TestModels(unittest.TestCase):
    """数据模型测试"""
    
    def test_build_unit_id_stability(self):
        """测试 build_unit_id 稳定性：同样内容生成相同 unit_id"""
        raw_id = "test_raw_1"
        source_type = "dingtalk_doc"
        question = "什么是 Python？"
        answer = "Python 是一种编程语言"
        source_url = "https://example.com/doc1"
        
        unit_id1 = build_unit_id(raw_id, source_type, question, answer, source_url)
        unit_id2 = build_unit_id(raw_id, source_type, question, answer, source_url)
        
        self.assertEqual(unit_id1, unit_id2, "相同输入应生成相同的 unit_id")
    
    def test_build_unit_id_different_content(self):
        """测试 build_unit_id 对不同内容生成不同 ID"""
        raw_id = "test_raw_1"
        source_type = "dingtalk_doc"
        source_url = "https://example.com/doc1"
        
        unit_id1 = build_unit_id(raw_id, source_type, "问题1", "答案1", source_url)
        unit_id2 = build_unit_id(raw_id, source_type, "问题2", "答案2", source_url)
        
        self.assertNotEqual(unit_id1, unit_id2, "不同内容应生成不同的 unit_id")
    
    def test_normalize_text(self):
        """测试文本规范化"""
        text1 = "  这是  一个  测试  \n\n\n  文本  "
        text2 = "这是 一个 测试\n\n文本"
        
        normalized1 = normalize_text(text1)
        normalized2 = normalize_text(text2)
        
        self.assertEqual(normalized1, normalized2, "规范化后应相同")
    
    def test_evidence_substring_validation(self):
        """测试 evidence 子串校验：evidence 不在 chunk 时会降级并打标"""
        from kb_scraper.pipeline.unit_builder import build_knowledge_unit
        
        # 模拟 LLM 输出
        extracted = {
            "question": "什么是 Python？",
            "answer": "Python 是一种高级编程语言，具有简洁的语法和强大的功能。",
            "evidence": "这是不在 chunk 中的证据",  # 不在 chunk 中
            "source_url": "https://example.com/doc1",
            "tags": ["编程", "Python"],
            "confidence": 0.9,
        }
        
        chunk_text = "Python 是一种高级编程语言，具有简洁的语法和强大的功能。它被广泛用于 Web 开发、数据科学等领域。"
        
        unit = build_knowledge_unit(
            extracted=extracted,
            raw_id="test_raw_1",
            source_type="dingtalk_doc",
            title="Python 介绍",
            source_url="https://example.com/doc1",
            updated_at=datetime.utcnow().isoformat(),
            content_hash="test_hash",
            chunk_id="test_chunk_1",
            chunk_text=chunk_text,
        )
        
        self.assertIsNotNone(unit, "应该创建 unit（即使 evidence 不在 chunk 中）")
        self.assertTrue(unit.metadata.get("evidence_fallback"), "应该标记为降级")
        self.assertIn("Python", unit.evidence, "降级后的 evidence 应包含 chunk 内容")
    
    def test_upsert_idempotency(self):
        """测试 upsert 幂等：重复写入同 unit_id 不会生成重复记录"""
        from kb_scraper.store.database import DatabaseStore
        import tempfile
        import os
        
        # 创建临时数据库
        with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as f:
            db_path = f.name
        
        try:
            db_store = DatabaseStore(db_path=db_path)
            
            # 创建 unit
            unit = KnowledgeUnit(
                unit_id="test_unit_1",
                raw_id="test_raw_1",
                source_type="dingtalk_doc",
                question="测试问题",
                answer="测试答案",
                evidence="测试证据",
                source_url="https://example.com/doc1",
                tags=[],
                entities=[],
                updated_at=datetime.utcnow().isoformat(),
                created_at=datetime.utcnow().isoformat(),
            )
            
            # 第一次保存
            result1 = db_store.save_knowledge_unit(unit)
            self.assertTrue(result1, "第一次保存应该成功")
            
            # 第二次保存（相同 unit_id）
            result2 = db_store.save_knowledge_unit(unit)
            self.assertTrue(result2, "第二次保存应该成功（幂等）")
            
            # 验证只有一条记录
            retrieved = db_store.get_unit("test_unit_1")
            self.assertIsNotNone(retrieved, "应该能获取到 unit")
            self.assertEqual(retrieved.unit_id, "test_unit_1", "unit_id 应该匹配")
            
            # 验证数据库中的记录数
            import sqlite3
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM knowledge_units WHERE unit_id = ?", ("test_unit_1",))
            count = cursor.fetchone()[0]
            conn.close()
            
            self.assertEqual(count, 1, "应该只有一条记录")
        finally:
            # 清理临时文件
            if os.path.exists(db_path):
                os.unlink(db_path)


if __name__ == '__main__':
    unittest.main()






























