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
                title = c.get("title") or ""
                url = c.get("source_url") or ""
                print(f"- 《{title}》({url})")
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

