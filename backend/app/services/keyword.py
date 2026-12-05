"""关键词库领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

关键词库的“适用范围”调整与分句命中裁定由 ``risk_ruling`` 编排服务和
``app.domain.hit_rules`` 引擎承担；本类在通用资源骨架之外暴露同名领域入口，
方便服务层与路由共用同一套规则。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class KeywordService(BaseModuleService):
    MODULE = "keyword"
    ENTITY = "关键词"
    OPERATION_TERM = "词库确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["关键词", "风险权重", "匹配模式", "所属类别", "负责人", "附注"]
    REQUIRED_FIELDS = ["关键词", "风险权重", "匹配模式"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"词库确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def analyze_text(self, text: str, ruling_version_id: str | None = None) -> dict[str, Any]:
        """用当前（或指定版本的）词库裁定对条款原文做分句命中裁定。"""
        from app.services.risk_ruling import risk_ruling

        return risk_ruling.analyze(text, ruling_version_id)

    def ruling_versions(self) -> list[dict[str, Any]]:
        """列出全部不可变词库裁定版本。"""
        from app.services.risk_ruling import risk_ruling

        return risk_ruling.list_versions()

    def current_ruling(self) -> dict[str, Any]:
        from app.services.risk_ruling import risk_ruling

        return risk_ruling.ensure_current_version()

    def change_scope(
        self,
        *,
        scope_policy: str | None = None,
        changes: list[dict[str, Any]] | None = None,
        publisher: str = "审核者",
        change_note: str = "",
    ) -> dict[str, Any]:
        """调整词库适用范围并发布新的词库裁定版本。"""
        from app.services.risk_ruling import risk_ruling

        return risk_ruling.publish_scope_change(
            scope_policy=scope_policy,
            changes=changes,
            publisher=publisher,
            change_note=change_note,
        )

    def after_update(
        self, entry: dict[str, Any], changed: dict[str, Any], values: dict[str, Any]
    ) -> None:
        """通过通用更新接口改动“适用范围/风险权重”时，自动发布新词库裁定。"""
        if not ({"适用范围", "风险权重", "启用"} & set(changed)):
            return
        try:
            from app.services.risk_ruling import risk_ruling

            change = {"id": entry.get("id")}
            if "适用范围" in changed:
                change["适用范围"] = changed["适用范围"]
            if "风险权重" in changed:
                change["风险权重"] = changed["风险权重"]
            if "启用" in changed:
                change["启用"] = changed["启用"]
            risk_ruling.publish_scope_change(
                changes=[change],
                publisher=str(values.get("publisher") or "审核者"),
                change_note=f"经关键词库登记更新「{entry.get('关键词')}」适用范围/权重",
            )
        except Exception:  # 版本发布失败不应让字段更新回滚（更新已提交）
            import logging

            logging.getLogger("keyword").exception(
                "关键词 %s 更新后发布词库裁定失败", entry.get("id")
            )
