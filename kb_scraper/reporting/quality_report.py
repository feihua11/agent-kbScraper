"""质检报告生成模块"""
import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class QualityReportGenerator:
    """质检报告生成器"""

    def __init__(self, report_dir: str = "outputs"):
        """
        初始化报告生成器

        Args:
            report_dir: 报告输出目录
        """
        self.report_dir = Path(report_dir)
        self.report_dir.mkdir(parents=True, exist_ok=True)

    def generate_report(
        self,
        run_id: str,
        metrics: Dict[str, Any],
        low_quality_samples: List[Dict[str, Any]],
        duplicates_top: List[Dict[str, Any]],
        top_flags: Dict[str, int],
        top_errors: Dict[str, int],
    ) -> tuple[str, str]:
        """
        生成质检报告（Markdown + JSON）

        Args:
            run_id: 运行 ID
            metrics: 运行指标
            low_quality_samples: 低质量样本列表
            duplicates_top: 重复知识 TopN
            top_flags: 旗标统计
            top_errors: 错误统计

        Returns:
            (markdown_path, json_path) 元组
        """
        run_dir = self.report_dir / f"run_{run_id}"
        run_dir.mkdir(parents=True, exist_ok=True)

        # 生成 JSON 报告
        json_path = run_dir / "report.json"
        json_data = {
            "run_metrics": metrics,
            "top_flags": top_flags,
            "top_errors": top_errors,
            "low_quality_samples": low_quality_samples,
            "duplicates_top": duplicates_top,
        }
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(json_data, f, ensure_ascii=False, indent=2)

        # 生成 Markdown 报告
        md_path = run_dir / "report.md"
        md_content = self._generate_markdown(
            run_id, metrics, low_quality_samples, duplicates_top, top_flags, top_errors
        )
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md_content)

        logger.info(f"质检报告已生成: {md_path}, {json_path}")
        return str(md_path), str(json_path)

    def _generate_markdown(
        self,
        run_id: str,
        metrics: Dict[str, Any],
        low_quality_samples: List[Dict[str, Any]],
        duplicates_top: List[Dict[str, Any]],
        top_flags: Dict[str, int],
        top_errors: Dict[str, Any],
    ) -> str:
        """生成 Markdown 报告内容"""
        lines = []
        lines.append("# 质检报告")
        lines.append("")
        lines.append(f"**运行 ID**: `{run_id}`")
        lines.append(f"**生成时间**: {datetime.utcnow().isoformat()}")
        lines.append("")

        # 1. 概览
        lines.append("## 1. 概览")
        lines.append("")
        lines.append("| 指标 | 值 |")
        lines.append("|------|-----|")
        lines.append(f"| 运行时间 | {metrics.get('started_at', 'N/A')} - {metrics.get('finished_at', 'N/A')} |")
        lines.append(f"| 数据源 | {metrics.get('source', 'N/A')} |")
        lines.append(f"| 运行模式 | {metrics.get('mode', 'N/A')} |")
        lines.append(f"| Raw Items 总数 | {metrics.get('raw_items_total', 0)} |")
        lines.append(f"| Raw Items 已处理 | {metrics.get('raw_items_processed', 0)} |")
        lines.append(f"| Raw Items 跳过 | {metrics.get('raw_items_skipped', 0)} |")
        lines.append(f"| Raw Items 失败 | {metrics.get('raw_items_failed', 0)} |")
        lines.append(f"| Knowledge Units 总数 | {metrics.get('units_total', 0)} |")
        lines.append(f"| 低质量数量 | {metrics.get('low_quality_count', 0)} |")
        lines.append(f"| 低质量率 | {metrics.get('low_quality_ratio', 0.0):.2%} |")
        lines.append(f"| 重复数量 | {metrics.get('duplicate_unit_count', 0)} |")
        lines.append(f"| 重复率 | {metrics.get('duplicate_unit_ratio', 0.0):.2%} |")
        lines.append(f"| 平均质量分 | {metrics.get('avg_quality_score', 0.0):.2f} |")
        lines.append(f"| P50 质量分 | {metrics.get('p50_quality_score', 0.0):.2f} |")
        lines.append(f"| P10 质量分 | {metrics.get('p10_quality_score', 0.0):.2f} |")
        lines.append(f"| Schema 失败数 | {metrics.get('schema_fail_count', 0)} |")
        lines.append(f"| 提取失败数 | {metrics.get('extraction_fail_count', 0)} |")
        lines.append("")

        # 2. 旗标分布
        lines.append("## 2. 旗标分布")
        lines.append("")
        if top_flags:
            lines.append("| 旗标 | 出现次数 |")
            lines.append("|------|---------|")
            for flag, count in sorted(top_flags.items(), key=lambda x: x[1], reverse=True)[:20]:
                lines.append(f"| `{flag}` | {count} |")
        else:
            lines.append("无旗标数据")
        lines.append("")

        # 3. 错误分布
        lines.append("## 3. 错误分布")
        lines.append("")
        if top_errors:
            lines.append("| 错误类型 | 出现次数 |")
            lines.append("|---------|---------|")
            for error, count in sorted(top_errors.items(), key=lambda x: x[1], reverse=True)[:20]:
                lines.append(f"| `{error}` | {count} |")
        else:
            lines.append("无错误数据")
        lines.append("")

        # 4. 抽样审查
        lines.append("## 4. 抽样审查")
        lines.append("")
        if low_quality_samples:
            for i, sample in enumerate(low_quality_samples[:20], 1):
                lines.append(f"### 样本 {i}")
                lines.append("")
                lines.append(f"- **ID**: `{sample.get('id', 'N/A')}`")
                lines.append(f"- **Raw ID**: `{sample.get('raw_id', 'N/A')}`")
                lines.append(f"- **质量分**: {sample.get('quality_score', 0.0):.2f}")
                lines.append(f"- **质量等级**: `{sample.get('quality_level', 'N/A')}`")
                lines.append(f"- **旗标**: {', '.join(f'`{f}`' for f in sample.get('quality_flags', []))}")
                lines.append(f"- **来源 URL**: {sample.get('source_url', 'N/A')}")
                lines.append("")
                lines.append(f"**问题**: {sample.get('question', 'N/A')[:200]}")
                lines.append("")
                lines.append(f"**答案**: {sample.get('answer', 'N/A')[:300]}...")
                lines.append("")
                lines.append(f"**证据**: {sample.get('evidence', 'N/A')[:200]}...")
                lines.append("")
                lines.append("---")
                lines.append("")
        else:
            lines.append("无低质量样本")
        lines.append("")

        # 5. 重复知识 TopN
        if duplicates_top:
            lines.append("## 5. 重复知识 TopN")
            lines.append("")
            lines.append("| Unit Hash | 出现次数 | 示例 Question |")
            lines.append("|-----------|---------|--------------|")
            for dup in duplicates_top[:10]:
                lines.append(
                    f"| `{dup.get('unit_hash', 'N/A')[:16]}...` | {dup.get('count', 0)} | {dup.get('question', 'N/A')[:50]}... |"
                )
            lines.append("")

        # 6. 建议项
        lines.append("## 6. 建议项")
        lines.append("")
        suggestions = self._generate_suggestions(metrics, top_flags)
        for suggestion in suggestions:
            lines.append(f"- {suggestion}")
        lines.append("")

        # 7. 附录：配置快照（脱敏）
        lines.append("## 7. 附录：配置快照（脱敏）")
        lines.append("")
        config_snapshot = metrics.get("config_snapshot", {})
        if config_snapshot:
            # 脱敏处理
            safe_config = self._sanitize_config(config_snapshot)
            lines.append("```json")
            lines.append(json.dumps(safe_config, ensure_ascii=False, indent=2))
            lines.append("```")
        else:
            lines.append("无配置快照")
        lines.append("")

        return "\n".join(lines)

    def _generate_suggestions(self, metrics: Dict[str, Any], top_flags: Dict[str, int]) -> List[str]:
        """根据指标和旗标生成建议"""
        suggestions = []

        low_quality_ratio = metrics.get("low_quality_ratio", 0.0)
        if low_quality_ratio > 0.2:
            suggestions.append(f"低质量率较高（{low_quality_ratio:.2%}），建议检查提取逻辑和 LLM 输出质量")

        if top_flags.get("NO_EVIDENCE", 0) > 0:
            suggestions.append("存在大量 NO_EVIDENCE 旗标，建议在 extract 时强制要求 evidence 字段")

        if top_flags.get("ANSWER_TOO_SHORT", 0) > 0:
            suggestions.append("存在大量 ANSWER_TOO_SHORT 旗标，建议检查答案提取逻辑")

        if top_flags.get("LLM_REFUSAL", 0) > 0:
            suggestions.append("存在 LLM_REFUSAL 旗标，可能 LLM 未正确提取信息，建议优化 prompt")

        duplicate_ratio = metrics.get("duplicate_unit_ratio", 0.0)
        if duplicate_ratio > 0.1:
            suggestions.append(f"重复率较高（{duplicate_ratio:.2%}），建议检查去重逻辑")

        avg_score = metrics.get("avg_quality_score", 100.0)
        if avg_score < 70:
            suggestions.append(f"平均质量分较低（{avg_score:.2f}），建议全面检查数据质量")

        return suggestions

    def _sanitize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """脱敏配置（移除敏感信息）"""
        safe_config = {}
        sensitive_keys = ["api_key", "token", "client_secret", "password", "secret"]

        def sanitize_dict(d: Dict[str, Any]) -> Dict[str, Any]:
            result = {}
            for k, v in d.items():
                if any(sk in k.lower() for sk in sensitive_keys):
                    result[k] = "***REDACTED***"
                elif isinstance(v, dict):
                    result[k] = sanitize_dict(v)
                elif isinstance(v, list):
                    result[k] = [sanitize_dict(item) if isinstance(item, dict) else item for item in v]
                else:
                    result[k] = v
            return result

        return sanitize_dict(config)






























