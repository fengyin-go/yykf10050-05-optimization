"""风险评估领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

“评估确认”即风险评估签字：不再是单纯的状态翻转，而是经由
``risk_ruling`` 做词库裁定版本核对——候选所用药库版本与当前适用版本
不一致时返回签字冲突和一套可核对证据；版本一致才生成冻结的签字回执。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class RiskResultService(BaseModuleService):
    MODULE = "risk_result"
    ENTITY = "风险评估"
    OPERATION_TERM = "评估确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["评估编号", "条款编号", "风险等级", "置信度值", "负责人", "附注"]
    REQUIRED_FIELDS = ["评估编号", "条款编号", "风险等级"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"评估确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    SIGN_ACTIONS = {"评估确认", "签字", "风险签字", "确认签字"}

    def handle_action(self, entry_id: int, action: str, payload: Any = None) -> dict[str, Any]:
        if action in self.SIGN_ACTIONS:
            from app.services.risk_ruling import risk_ruling

            return risk_ruling.sign(entry_id, payload)
        return super().handle_action(entry_id, action, payload)

    def evidence(self, entry_id: int) -> dict[str, Any]:
        """核对该评估的候选裁定、版本一致性与当前可核对证据。"""
        from app.services.risk_ruling import risk_ruling

        return risk_ruling.evidence(entry_id)

    def recompute_candidate(self, entry_id: int) -> dict[str, Any]:
        """按当前词库裁定重算仍待签的候选。"""
        from app.services.risk_ruling import risk_ruling

        return risk_ruling.recompute(entry_id)

    def signature_record(self, entry_id: int) -> dict[str, Any] | None:
        """打开已签字记录：原来的两处判据与当时等级。"""
        from app.services.risk_ruling import risk_ruling

        return risk_ruling.signature(entry_id)
