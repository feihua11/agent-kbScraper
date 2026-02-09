"""命令行接口"""
import argparse
import logging
import sys
from pathlib import Path

from .store.database import DatabaseStore
from .store.jsonl_exporter import JSONLExporter
from .connectors.demo import DemoConnector
from .pipeline.chunker import Chunker
from .pipeline.extractor import Extractor
from .pipeline.pipeline import Pipeline
from .llm.demo import DemoLLMClient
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
    
    # 初始化数据库
    db_path = config.get('store', {}).get('db_path', 'kb_scraper.db')
    db_store = DatabaseStore(db_path=db_path)
    
    # 获取原始数据
    raw_items = db_store.get_raw_items(limit=args.limit, incremental=args.incremental)
    if not raw_items:
        logger.warning("没有可处理的 RawItem")
        return
    
    # 初始化 Pipeline
    llm_client = DemoLLMClient()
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
        try:
            units = pipeline.process(item)
            for unit in units:
                if db_store.save_knowledge_unit(unit):
                    all_units.append(unit)
                else:
                    logger.error(f"保存 KnowledgeUnit 失败: {unit.id}")
        except Exception as e:
            logger.error(f"处理 RawItem {item.id} 失败: {e}")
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
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == '__main__':
    main()

