"""条款抽取领域服务：登记条款即提交分类请求，执行分句语境关键词命中裁定。

条款登记是本场景的“现有登记入口”：POST /api/clause 提交条款原文后，
服务用当前词库裁定版本对原文做分句命中裁定，把每处命中的有效/排除
结论与原文依据挂到条款记录上，并生成一条待签字的风险评估候选。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ClauseService(BaseModuleService):
    MODULE = "clause"
    ENTITY = "条款"
    OPERATION_TERM = "条款确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["条款编号", "条款内容", "条款分类", "关联合同", "负责人", "附注"]
    # 分类由命中裁定引擎给出；条款编号缺省时自动补号，保证登记入口可直接提交原文。
    REQUIRED_FIELDS = ["条款内容"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"条款确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        values = dict(values or {})
        if not str(values.get("条款编号") or "").strip():
            rows = store.rows(self.MODULE)
            next_id = max((int(row.get("id", 0) or 0) for row in rows), default=0) + 1
            values["条款编号"] = f"CLAU-{next_id:04d}"
        if not str(values.get("条款分类") or "").strip():
            values["条款分类"] = "待裁定"
        return super()._create_entry(values)

    def after_create(self, entry: dict[str, Any]) -> None:
        """登记事务内：跑一次只读裁定，把证据挂到条款记录上一并持久化。"""
        text = str(entry.get("条款内容") or "")
        if not text.strip():
            return
        try:
            from app.services.risk_ruling import risk_ruling

            analysis = risk_ruling.analyze_readonly(text)
        except Exception:  # 裁定失败不应阻断条款登记本身
            return
        entry["classification"] = analysis
        entry["裁定状态"] = "已完成分句命中裁定"
        if str(entry.get("条款分类") or "").strip() in ("", "待裁定"):
            entry["条款分类"] = analysis.get("条款分类建议", "担保赔偿条款")

    def after_registration(self, entry: dict[str, Any], payload: Any = None) -> None:
        """登记提交后：生成带完整命中证据的风险评估候选（独立事务）。"""
        text = str(entry.get("条款内容") or "")
        if not text.strip():
            return
        try:
            from app.services.risk_ruling import risk_ruling

            risk_row = risk_ruling.create_candidate_for_clause(entry)
            if risk_row:
                entry["关联风险评估id"] = risk_row.get("id")
        except Exception:  # 编排失败保留条款登记结果，错误留在日志
            import logging

            logging.getLogger("clause").exception(
                "条款 %s 生成风险评估候选失败", entry.get("条款编号")
            )
