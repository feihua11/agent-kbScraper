from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


@dataclass
class Alert:
    ts: str
    level: str
    type: str
    message: str
    metrics_snapshot: Dict[str, Any]


class AlertEngine:
    """根据窗口指标和阈值生成告警。"""

    def evaluate(self, metrics: Dict[str, Any], thresholds: Dict[str, Any], ts: str) -> List[Alert]:
        alerts: List[Alert] = []

        def _get(name: str) -> float:
            try:
                return float(metrics.get(name, 0.0))
            except Exception:
                return 0.0

        er = _get("empty_recall_rate")
        if er > float(thresholds.get("empty_recall_rate", 1.0)):
            alerts.append(
                Alert(
                    ts=ts,
                    level="warn",
                    type="EMPTY_RECALL",
                    message=f"空召回率过高: {er:.3f}",
                    metrics_snapshot=metrics,
                )
            )

        lg = _get("low_grounded_rate")
        if lg > float(thresholds.get("low_grounded_rate", 1.0)):
            alerts.append(
                Alert(
                    ts=ts,
                    level="warn",
                    type="LOW_GROUNDED",
                    message=f"低 groundedness 比例过高: {lg:.3f}",
                    metrics_snapshot=metrics,
                )
            )

        cr = _get("clarified_rate")
        if cr > float(thresholds.get("clarify_rate", 1.0)):
            alerts.append(
                Alert(
                    ts=ts,
                    level="warn",
                    type="CLARIFY_RATE",
                    message=f"反问比例过高: {cr:.3f}",
                    metrics_snapshot=metrics,
                )
            )

        p95 = _get("p95_latency_ms")
        if p95 > float(thresholds.get("p95_latency_ms", 1e9)):
            alerts.append(
                Alert(
                    ts=ts,
                    level="warn",
                    type="LATENCY",
                    message=f"p95 延迟过高: {p95:.1f} ms",
                    metrics_snapshot=metrics,
                )
            )

        return alerts




























