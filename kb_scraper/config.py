"""配置管理"""
import yaml
import logging
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = {
    'connector': {
        'type': 'demo',
        'base_path': 'samples/sample_docs',
        'dingtalk': {
            'base_url': 'https://oapi.dingtalk.com',
            'token': '',
            'space_id': None,
            'page_size': 50,
            'timeout': 30
        },
        'dingtalk_docs': {
            'corp_id': '',
            'client_id': '',
            'client_secret': '',
            'base_url': 'https://oapi.dingtalk.com',
            'mode': 'my_docs',
            'union_id': '',
            'workspace_id': '',
            'page_size': 50,
            'timeout': 30,
            'cache_type': 'sqlite',
            'cache_path': '.dingtalk_token_cache.db'
        }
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
        'provider': 'dummy',
        'openai_compat': {
            'base_url': 'https://api.openai.com',
            'api_key': '',
            'model': 'gpt-4o-mini',
            'timeout': 30
        }
    },
    'milvus': {
        'uri': 'http://127.0.0.1:19530',
        'token': '',
        'db': 'default',
        'collection': 'kb_scraper_qa',
        'dim': 1024,
        'index_type': 'HNSW',
        'metric_type': 'COSINE',
        'consistency_level': 'Bounded',
        'batch_size': 128,
        'overwrite_schema': False,
        'drop_before_create': False
    },
    'embedding': {
        'provider': 'openai_compatible',
        'model': 'text-embedding-3-large',
        'base_url': 'https://api.openai.com',
        'api_key': '',
        'timeout': 30
    },
    'quality': {
        'enable_llm_judge': False,
        'llm_judge_model': '',
        'sample_rate': 0.1,
        'judge_timeout': 20,
        'block_low_quality': True,
        'min_quality_score': 80,
        'alert_on_low_quality_ratio': 0.2,
        'alert_on_fail_count': 50
    },
    'scheduler': {
        'enabled': True,
        'mode': 'cron',
        'dry_run': False,
        'lock_file': '.kb_scraper.lock'
    },
    'runtime': {
        'run_name': 'hourly_sync',
        'max_runtime_minutes': 50,
        'exit_on_error': False
    },
    'safety': {
        'enable_vector_write': True,
        'enable_delete_before_upsert': True,
        'enable_rollback': True
    },
    'alerts': {
        'enabled': True,
        'channels': ['console', 'file'],
        'alert_log': 'outputs/alerts.log'
    },
    'cleanup': {
        'keep_run_reports_days': 30,
        'keep_logs_days': 14
    },
    'bm25': {
        'engine': 'opensearch',
        'base_url': 'http://127.0.0.1:9200',
        'username': '',
        'password': '',
        'index': 'kb_scraper_bm25',
        'timeout': 30,
        'verify_ssl': True,
        'shards': 1,
        'replicas': 0,
        'refresh': 'false',
        'analyzer': 'ik_smart',
        'recreate_index': False,
        'batch_size': 500
    },
    'rewrite': {
        'enabled': True,
        'max_rewrites': 5,
        'min_rewrites': 2,
        'mode': 'llm',  # rule | llm | hybrid
        'timeout': 20,
        'max_retries': 2,
        'temperature': 0.2,
        'guardrails': {
            'max_chars': 80,
            'banned_patterns': ['帮我写', '生成代码', '小说', '骂人'],
            'similarity_threshold': 0.92,
            'keep_original': True
        },
        'entity_linking': {
            'enabled': True,
            'top_entities': 8,
            'inject_style': 'append'  # append | parentheses
        },
        'term_dict': {
            'enabled': True,
            'source': 'sqlite',  # sqlite | file
            'file_path': 'resources/terms.json'
        },
        'logging': {
            'save_audit': True,
            'audit_table': 'query_audit'
        }
    },
    'hybrid': {
        'enabled': True,
        'topk_bm25': 50,
        'topk_vec': 50,
        'fusion': {
            'method': 'weighted_sum',      # weighted_sum | rrf
            'w_bm25': 0.55,
            'w_vec': 0.45,
            'normalize': 'minmax',        # minmax | zscore | rank
            'dedup_key': 'unit_id',       # unit_id | raw_id
            'tie_breaker': 'rerank',      # 预留给 rerank
            'max_candidates': 120,
        },
        'filters': {
            'enable': True,
            'tags': [],
            'entities': [],
            'updated_after': '',
            'updated_before': '',
        },
        'use_rewrites': True,
        'max_rewrites_used': 4,
        'logging': {
            'save_trace': True,
            'trace_table': 'retrieval_trace',
        },
    },
    'reranker': {
        'enabled': True,
        'provider': 'http',      # http | local | none
        'topn': 10,
        'input_topk': 80,
        'timeout': 20,
        'max_retries': 2,
        'batch_size': 32,
        'truncate': {
            'max_question_chars': 120,
            'max_answer_chars': 800,
            'max_evidence_chars': 600,
            'prefer_evidence': True,
        },
        'scoring': {
            'normalize': 'softmax',   # softmax | minmax | none
            'temperature': 1.0,
        },
        'guards': {
            'drop_empty_payload': True,
            'penalize_low_quality': True,
            'low_quality_threshold': 80,
            'low_quality_penalty': 0.15,
        },
        'http': {
            'base_url': 'http://rerank.service',
            'api_key': '',
            'model': 'bge-reranker-large',
            'path': '/v1/rerank',
        },
        'local': {
            'model_name': '',
        },
        'logging': {
            'save_trace': True,
            'trace_table': 'rerank_trace',
        },
    },
    'neo4j': {
        'uri': 'bolt://localhost:7687',
        'username': 'neo4j',
        'password': 'password',
        'database': 'neo4j',
        'enabled': True,
        'batch_size': 100,
        'recreate': False,
        'logging': {
            'save_sync_log': True,
            'sync_table': 'graph_sync_log',
        },
    },
    'graph_rag': {
        'enabled': True,
        'max_entities': 5,
        'hop': 2,
        'max_docs': 50,
        'max_units': 200,
        'prefer_metric': True,
        'fallback_to_hybrid': True,
        'filters': {
            'use_doc_scope': True,
            'use_unit_scope': False,
            'use_tag_boost': True,
        },
        'explanation': {
            'enabled': True,
            'max_paths': 3,
            'style': 'bullets',  # bullets | inline
        },
        'logging': {
            'save_trace': True,
            'trace_table': 'graph_rag_trace',
        },
    },
    'observability': {
        'enabled': True,
        'storage': 'sqlite',  # sqlite | jsonl | both
        'log_dir': 'outputs/obs',
        'sample_rate': 1.0,
        'redact': {
            'enabled': True,
            'keys': ['api_key', 'password', 'token', 'secret'],
        },
        'metrics': {
            'window_minutes': 60,
            'buckets_latency_ms': [200, 500, 1000, 2000, 5000, 10000],
        },
        'alerts': {
            'enabled': True,
            'channels': ['console', 'file'],
            'alert_log': 'outputs/alerts.log',
            'thresholds': {
                'empty_recall_rate': 0.15,
                'low_grounded_rate': 0.20,
                'clarify_rate': 0.35,
                'error_rate': 0.05,
                'p95_latency_ms': 3000,
                'avg_latency_ms': 1200,
                'rerank_fail_rate': 0.10,
                'graph_fallback_rate': 0.40,
            },
        },
        'retention': {
            'keep_days': 30,
        },
    },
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

