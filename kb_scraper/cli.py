"""命令行接口"""
import argparse
import logging
import sys
from pathlib import Path

from .store.database import DatabaseStore
from .store.jsonl_exporter import JSONLExporter
from .store.sqlite import SQLiteProcessState
from .connectors.demo import DemoConnector
from .pipeline.chunker import Chunker
from .pipeline.extractor import Extractor
from .pipeline.pipeline import Pipeline
from .llm.client import DummyLLMClient
from .config import load_config

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def setup_logging(level: str = "INFO"):
    """设置日志级别"""
    logging.getLogger().setLevel(getattr(logging, level.upper()))


def fetch_command(args):
    """fetch 命令处理"""
    logger.info(f"开始 fetch，limit={args.limit}")
    
    # 加载配置
    config = load_config()
    
    # 初始化连接器
    connector = DemoConnector(
        base_path=config.get('connector', {}).get('base_path', 'samples/sample_docs')
    )
    
    # 初始化数据库
    db_path = config.get('store', {}).get('db_path', 'kb_scraper.db')
    db_store = DatabaseStore(db_path=db_path)
    
    # 获取数据并保存
    count = 0
    for item in connector.fetch(limit=args.limit):
        if db_store.save_raw_item(item):
            count += 1
        else:
            logger.error(f"保存失败: {item.id}")
    
    logger.info(f"fetch 完成，共处理 {count} 个 RawItem")


def run_command(args):
    """run 命令处理"""
    logger.info(f"开始 run，limit={args.limit}, incremental={args.incremental}")
    
    # 加载配置
    config = load_config()
    
    # 初始化数据库与增量状态
    db_path = config.get('store', {}).get('db_path', 'kb_scraper.db')
    db_store = DatabaseStore(db_path=db_path)
    state_store = SQLiteProcessState(db_path=db_path)

    # 获取原始数据（增量逻辑在下游处理）
    raw_items = db_store.get_raw_items(limit=args.limit, incremental=False)
    if not raw_items:
        logger.warning("没有可处理的 RawItem")
        return
    
    # 初始化 Pipeline（使用 DummyLLMClient，后续可替换为真实 LLM 实现）
    llm_client = DummyLLMClient()
    chunker = Chunker(
        chunk_size=config.get('pipeline', {}).get('chunk_size', 1000),
        chunk_overlap=config.get('pipeline', {}).get('chunk_overlap', 200)
    )
    extractor = Extractor(llm_client=llm_client)
    pipeline = Pipeline(chunker=chunker, extractor=extractor)
    
    # 初始化导出器
    jsonl_path = config.get('store', {}).get('jsonl_path', 'knowledge_units.jsonl')
    jsonl_exporter = JSONLExporter(output_path=jsonl_path)
    
    # 处理每个 RawItem
    all_units = []
    for item in raw_items:
        # 计算内容哈希
        content_hash = state_store.compute_hash(item.content)

        # 增量模式：如果内容未变化且已有状态，则跳过
        if args.incremental and not state_store.should_process(item.id, content_hash):
            logger.info(f"增量模式：RawItem {item.id} 内容未变化，跳过处理")
            continue

        try:
            units = pipeline.process(item)
            for unit in units:
                if db_store.save_knowledge_unit(unit):
                    all_units.append(unit)
                else:
                    logger.error(f"保存 KnowledgeUnit 失败: {unit.id}")

            # 只要流程未抛异常，就认为处理成功
            state_store.update_state(
                raw_id=item.id,
                content_hash=content_hash,
                status="success",
                error=None,
            )
        except Exception as e:
            logger.error(f"处理 RawItem {item.id} 失败: {e}")
            # 记录失败状态和错误信息
            state_store.update_state(
                raw_id=item.id,
                content_hash=content_hash,
                status="failed",
                error=str(e),
            )
            continue
    
    # 导出 JSONL
    if all_units:
        jsonl_exporter.export(all_units, append=False)
        logger.info(f"run 完成，共生成 {len(all_units)} 个 KnowledgeUnit")
    else:
        logger.warning("没有生成任何 KnowledgeUnit")


def sync_command(args):
    """sync 命令：将知识单元同步到向量库和BM25索引"""
    logger.info(f"开始同步知识单元到向量库和BM25索引")
    
    # 加载配置
    config = load_config()
    
    # 初始化数据库
    db_path = config.get('store', {}).get('db_path', 'kb_scraper.db')
    db_store = DatabaseStore(db_path=db_path)
    
    # 获取所有知识单元
    from .models import KnowledgeUnit
    import sqlite3
    
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    if args.limit:
        cursor.execute("SELECT * FROM knowledge_units LIMIT ?", (args.limit,))
    else:
        cursor.execute("SELECT * FROM knowledge_units")
    
    rows = cursor.fetchall()
    conn.close()
    
    if not rows:
        logger.warning("没有找到知识单元，请先运行: python -m kb_scraper.cli run")
        return
    
    # 转换为 KnowledgeUnit 对象
    units = []
    for row in rows:
        try:
            unit = KnowledgeUnit.from_dict(dict(row))
            units.append(unit)
        except Exception as e:
            logger.error(f"解析知识单元失败: {e}")
            continue
    
    logger.info(f"找到 {len(units)} 个知识单元，开始同步...")
    
    # 同步到 Milvus
    milvus_cfg = config.get('milvus', {}) or {}
    embed_cfg = config.get('embedding', {}) or {}
    
    if milvus_cfg.get('enabled', True):
        try:
            from .store.milvus_store import MilvusVectorStore
            from .llm.embeddings import EmbeddingClient
            from .vector_models import VectorRecord
            
            vec_store = MilvusVectorStore(milvus_cfg)
            dim = int(milvus_cfg.get('dim', 1024))
            emb_client = EmbeddingClient(
                base_url=embed_cfg.get('base_url', 'https://api.openai.com'),
                api_key=embed_cfg.get('api_key', ''),
                model=embed_cfg.get('model', 'text-embedding-3-large'),
                timeout=int(embed_cfg.get('timeout', 30)),
                dim=dim,
                max_retries=int(embed_cfg.get('max_retries', 4))
            )
            
            # 批量处理（阿里云 DashScope 限制 batch size <= 10）
            batch_size = 10  # 根据 API 限制调整
            total_synced = 0
            for i in range(0, len(units), batch_size):
                batch = units[i:i+batch_size]
                
                # 生成向量
                questions = [u.question or u.answer[:100] for u in batch]
                try:
                    embeddings = emb_client.embed_texts(questions)
                except Exception as e:
                    logger.error(f"生成向量失败: {e}")
                    continue
                
                # 构建 VectorRecord
                records = []
                for unit, embedding in zip(batch, embeddings):
                    record = VectorRecord(
                        id=unit.unit_id or unit.id or f"vec_{unit.raw_id}",
                        raw_id=unit.raw_id or unit.raw_item_id or "",
                        unit_id=unit.unit_id or unit.id or "",
                        question=unit.question or "",
                        answer=unit.answer or "",
                        evidence=unit.evidence or "",
                        source_url=unit.source_url or "",
                        tags=unit.tags or [],
                        updated_at=unit.updated_at or unit.created_at or "",
                        embedding=embedding
                    )
                    records.append(record)
                
                # 写入 Milvus
                try:
                    vec_store.upsert(records)
                    total_synced += len(records)
                    logger.info(f"已同步 {total_synced}/{len(units)} 个知识单元到 Milvus")
                except Exception as e:
                    logger.error(f"同步到 Milvus 失败: {e}")
            
            logger.info(f"Milvus 同步完成，共 {total_synced} 个知识单元")
        except Exception as e:
            logger.error(f"Milvus 同步失败: {e}")
    
    # 同步到 OpenSearch/BM25
    bm25_cfg = config.get('bm25', {}) or {}
    if bm25_cfg.get('enabled', True):
        try:
            from .store.bm25_store import Bm25Store, Bm25Doc
            
            bm25_store = Bm25Store(bm25_cfg)
            if not bm25_store.available:
                logger.warning("BM25 服务不可用，跳过同步")
            else:
                # 确保索引存在（如果创建失败，记录错误但继续）
                try:
                    bm25_store.ensure_index()
                    logger.info("OpenSearch 索引已创建/验证")
                except Exception as e:
                    logger.warning(f"创建 OpenSearch 索引失败: {e}，但会继续尝试同步数据")
                
                # 构建 Bm25Doc
                docs = []
                for unit in units:
                    doc = Bm25Doc(
                        id=Bm25Doc.build_id(
                            raw_id=unit.raw_id or unit.raw_item_id or "",
                            unit_id=unit.unit_id or unit.id or "",
                            question=unit.question or ""
                        ),
                        raw_id=unit.raw_id or unit.raw_item_id or "",
                        unit_id=unit.unit_id or unit.id or "",
                        source_type=unit.source_type or "demo",
                        q_text=unit.question or unit.answer[:200] or "",
                        title=unit.title,
                        section_path=unit.section_path,
                        tags=unit.tags or [],
                        entities=unit.entities or [],
                        updated_at=unit.updated_at or unit.created_at or "",
                        source_url=unit.source_url or "",
                        answer_summary=unit.answer[:200] if unit.answer else ""
                    )
                    docs.append(doc)
                
                # 批量写入
                result = bm25_store.bulk_upsert(docs)
                logger.info(f"BM25 同步完成: {result}")
        except Exception as e:
            logger.error(f"BM25 同步失败: {e}")
    
    logger.info("同步完成")


def main():
    """主入口"""
    parser = argparse.ArgumentParser(
        description='KB Scraper - 知识库抓取和提取工具',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    
    subparsers = parser.add_subparsers(dest='command', help='可用命令')
    
    # fetch 命令
    fetch_parser = subparsers.add_parser('fetch', help='抓取数据')
    fetch_parser.add_argument(
        '--limit',
        type=int,
        default=None,
        help='限制抓取数量'
    )
    
    # run 命令
    run_parser = subparsers.add_parser('run', help='处理数据（chunk → extract → save）')
    run_parser.add_argument(
        '--limit',
        type=int,
        default=None,
        help='限制处理数量'
    )
    run_parser.add_argument(
        '--incremental',
        action='store_true',
        help='增量处理（只处理未处理过的项）'
    )
    
    # sync 命令
    sync_parser = subparsers.add_parser('sync', help='同步知识单元到向量库和BM25索引')
    sync_parser.add_argument(
        '--limit',
        type=int,
        default=None,
        help='限制同步数量（默认同步所有）'
    )
    
    # agent-ask 命令（LangGraph 工作流）
    agent_parser = subparsers.add_parser('agent-ask', help='使用 LangGraph 工作流进行智能问答（Step9）')
    agent_parser.add_argument(
        '--q',
        type=str,
        required=True,
        help='用户问题'
    )
    agent_parser.add_argument(
        '--user-id',
        type=str,
        default=None,
        help='用户 ID（可选，用于审计/ACL）'
    )
    agent_parser.add_argument(
        '--dept',
        type=str,
        default=None,
        help='部门标识（可选）'
    )
    agent_parser.add_argument(
        '--debug',
        action='store_true',
        help='打印各节点输出摘要（用于验收/排查）'
    )

    # eval-run 命令（离线评测）
    eval_run_parser = subparsers.add_parser('eval-run', help='运行离线评测（retrieval / e2e）')
    eval_run_parser.add_argument(
        '--dataset',
        type=str,
        required=True,
        help='评测数据集路径（JSONL）'
    )
    eval_run_parser.add_argument(
        '--mode',
        type=str,
        choices=['retrieval', 'e2e'],
        required=True,
        help='评测模式：retrieval 或 e2e'
    )
    eval_run_parser.add_argument(
        '--k',
        type=str,
        default="1,3,5,10,20",
        help='逗号分隔的 K 列表，用于 Recall@K（默认 1,3,5,10,20）'
    )
    eval_run_parser.add_argument(
        '--out',
        type=str,
        required=True,
        help='报告输出目录（例如 eval/reports/run_20250210）'
    )

    # eval-compare 命令
    eval_cmp_parser = subparsers.add_parser('eval-compare', help='对比两次离线评测结果')
    eval_cmp_parser.add_argument(
        '--baseline',
        type=str,
        required=True,
        help='baseline 报告路径（report.json）'
    )
    eval_cmp_parser.add_argument(
        '--current',
        type=str,
        required=True,
        help='current 报告路径（report.json）'
    )
    eval_cmp_parser.add_argument(
        '--out',
        type=str,
        required=True,
        help='对比报告输出路径（.md）'
    )

    # 日志级别
    parser.add_argument(
        '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        default='INFO',
        help='日志级别'
    )
    
    args = parser.parse_args()
    
    # 设置日志级别
    setup_logging(args.log_level)
    
    # 执行命令
    if args.command == 'fetch':
        fetch_command(args)
    elif args.command == 'run':
        run_command(args)
    elif args.command == 'sync':
        sync_command(args)
    elif args.command == 'agent-ask':
        from agent.graph import run_agent_once

        st = run_agent_once(
            query=args.q,
            user_id=args.user_id,
            dept=args.dept,
            debug=args.debug,
        )
        print("=" * 80)
        print("Agent Answer")
        print("=" * 80)
        print(st.final_answer or "(无回答)")
        print("\n引用：")
        if st.citations:
            for c in st.citations:
                title = c.get("title") or "未知文档"
                url = c.get("source_url") or ""
                if url:
                    print(f"- 《{title}》({url})")
                else:
                    print(f"- 《{title}》")
        else:
            print("(无引用)")

        if args.debug:
            print("\n--- Debug ---")
            print(f"intent/route: {st.intent} / {st.route}")
            print(f"rewrites: {st.rewrites}")
            gh = st.graph_hint or {}
            scope = (gh.get('doc_scope_raw_ids') or []) if isinstance(gh, dict) else []
            print(f"graph scope size: {len(scope)}")
            print(f"candidates: {len(st.candidates)}, reranked: {len(st.reranked)}")
            print(f"verification: {st.verification}")
            print(f"metrics: {st.metrics}")
    elif args.command == 'eval-run':
        from eval.runner import EvalRunner
        from eval.utils import parse_k_list

        ks = parse_k_list(args.k, default=[1, 3, 5, 10, 20])
        runner = EvalRunner()
        res = runner.run(
            dataset_path=args.dataset,
            mode=args.mode,
            k_values=ks,
            output_dir=args.out,
        )
        report = res["report"]["metrics_summary"]
        print("Eval summary:")
        print(report)
        print(f"Report saved to: {res['paths']['json']} , {res['paths']['md']}")
    elif args.command == 'eval-compare':
        from eval.compare import compare_reports

        diff_md = compare_reports(args.baseline, args.current)
        from pathlib import Path

        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(diff_md, encoding="utf-8")
        print(f"Compare report saved to: {out_path}")
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == '__main__':
    main()

