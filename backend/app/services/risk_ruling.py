"""风险命中裁定编排服务。

把三件事串成一条可核对的办理链：

1. 词库裁定版本：关键词库的“适用范围”每次调整都发布为不可变版本
   （规则快照 + 范围策略），候选与签字只引用具体版本；
2. 条款分类请求：条款登记（现有登记入口 POST /api/clause）后，用当前
   词库裁定对原文做分句命中裁定，生成待签的风险评估候选（含每处
   命中的有效/排除裁定与原文依据）；
3. 签字与冲突：签字时核对候选所用药库版本与当前版本是否一致；
   不一致即返回冲突和一套按当前词库重算的可核对证据，要求重算或
   退回条款，绝不同时采用更新前后两套计分；签字完成后冻结回执，
   旧签字随时可打开当时的两处判据与等级。
"""
from __future__ import annotations

import logging
from typing import Any

from app.domain.hit_rules import (
    POLICY_CONTEXT,
    evaluate_text,
    normalize_policy,
)
from app.domain.ruling_repo import RulingRepository, now_iso
from app.store import store

logger = logging.getLogger("risk_ruling")

# 词库尚未发布任何裁定版本时使用的初始版本号（与种子规则一致）。
INITIAL_VERSION_ID = "KWV-0001"


class RiskRulingService:
    def __init__(self) -> None:
        self.repo = RulingRepository(store.path)

    # ------------------------------------------------------------------
    # 词库规则与版本
    # ------------------------------------------------------------------

    def keyword_rules(self) -> list[dict[str, Any]]:
        """从关键词库模块记录读取当前规则（跳过未替换的占位样例）。"""
        rules: list[dict[str, Any]] = []
        for row in store.rows("keyword"):
            keyword = str(row.get("关键词", "") or "").strip()
            if not keyword or "样例" in keyword:
                continue
            rule = dict(row)
            rule.setdefault("规则编号", f"KW-R-{int(row.get('id', 0) or 0):03d}")
            rule["启用"] = row.get("启用", True) is not False
            rules.append(rule)
        return rules

    def _synthetic_initial_version(self) -> dict[str, Any]:
        return {
            "version_id": INITIAL_VERSION_ID,
            "version_no": 1,
            "published_at": now_iso(),
            "publisher": "系统初始化",
            "change_note": "初始分句语境命中规则：免责限定不跨分句，明确承担仍计分",
            "scope_policy": POLICY_CONTEXT,
            "rules": self.keyword_rules(),
        }

    def ensure_current_version(self) -> dict[str, Any]:
        """返回当前词库裁定版本；首次使用时把关键词库现状发布为 KWV-0001。"""
        current = self.repo.current_version()
        if current is not None:
            return current
        version = self._synthetic_initial_version()
        return self.repo.insert_version(version)

    def peek_current_version(self) -> dict[str, Any]:
        """只读获取当前版本；库未初始化时返回内存初始快照（不在此写库）。"""
        current = self.repo.current_version()
        return current if current is not None else self._synthetic_initial_version()

    def version_public(self, version: dict[str, Any]) -> dict[str, Any]:
        return {
            "version_id": version["version_id"],
            "version_no": version["version_no"],
            "published_at": version["published_at"],
            "publisher": version.get("publisher"),
            "change_note": version.get("change_note"),
            "scope_policy": version.get("scope_policy", POLICY_CONTEXT),
            "rule_count": len(version.get("rules", [])),
            "rules": version.get("rules", []),
            "is_current": bool(version.get("is_current", True)),
        }

    def list_versions(self) -> list[dict[str, Any]]:
        versions = self.repo.list_versions()
        if not versions:
            return [self.version_public(self.ensure_current_version())]
        return [self.version_public(v) for v in versions]

    def get_version(self, version_id: str) -> dict[str, Any] | None:
        version = self.repo.get_version(version_id)
        return self.version_public(version) if version else None

    def publish_scope_change(
        self,
        *,
        scope_policy: str | None = None,
        changes: list[dict[str, Any]] | None = None,
        publisher: str = "审核者",
        change_note: str = "",
    ) -> dict[str, Any]:
        """调整词库适用范围并发布新版本裁定；标记待签候选为版本过期。"""
        applied: list[dict[str, Any]] = []
        if changes:
            with store.edit("keyword"):
                rows = store.rows("keyword")
                for change in changes:
                    target = str(
                        change.get("关键词")
                        or change.get("规则编号")
                        or change.get("id")
                        or ""
                    ).strip()
                    row = next(
                        (
                            r
                            for r in rows
                            if str(r.get("关键词", "")) == target
                            or str(r.get("规则编号", "")) == target
                            or str(r.get("id", "")) == target
                        ),
                        None,
                    )
                    if row is None:
                        continue
                    for field in ("适用范围", "风险权重", "匹配模式", "所属类别", "附注"):
                        if field in change and change[field] is not None:
                            row[field] = change[field]
                    if change.get("启用") is not None:
                        row["启用"] = bool(change["启用"])
                    if change.get("scope_policy"):
                        row["适用范围"] = change["scope_policy"]
                    applied.append(
                        {
                            "id": row.get("id"),
                            "规则编号": row.get("规则编号"),
                            "关键词": row.get("关键词"),
                            "适用范围": row.get("适用范围"),
                            "风险权重": row.get("风险权重"),
                            "启用": row.get("启用", True),
                        }
                    )

        current = self.ensure_current_version()
        policy = (
            normalize_policy(scope_policy)
            if scope_policy
            else current.get("scope_policy", POLICY_CONTEXT)
        )
        version_no = self.repo.next_version_no()
        version_id = f"KWV-{version_no:04d}"
        note = change_note or (
            f"调整词库适用范围：{('、'.join(str(a['关键词']) for a in applied) or '词库策略')} "
            f"（{policy}）"
        )
        version = {
            "version_id": version_id,
            "version_no": version_no,
            "published_at": now_iso(),
            "publisher": publisher or "审核者",
            "change_note": note,
            "scope_policy": policy,
            "rules": self.keyword_rules(),
        }
        saved = self.repo.insert_version(version)

        # 仍待签字的风险候选保留其原候选证据与版本钉点，只标记过期，
        # 由签字冲突流程或显式重算切换到新版本；绝不原地混用两套计分。
        pending: list[dict[str, Any]] = []
        with store.edit("risk_result"):
            for row in store.rows("risk_result"):
                if row.get("status") in ("草稿", "待确认") and not row.get("签字记录"):
                    candidate = row.get("candidate") or row.get("候选裁定") or {}
                    old_version = row.get("ruling_version_id") or candidate.get(
                        "ruling_version_id"
                    )
                    row["裁定状态"] = "词库适用范围已调整，候选裁定待核对/重算"
                    row["scope_changed_at"] = now_iso()
                    row["candidate_stale"] = True
                    if isinstance(candidate, dict):
                        candidate["superseded_by"] = version_id
                        candidate["stale"] = True
                    pending.append(
                        {
                            "id": row.get("id"),
                            "评估编号": row.get("评估编号"),
                            "条款编号": row.get("条款编号"),
                            "候选版本": old_version,
                            "当前版本": version_id,
                        }
                    )

        return {
            "ok": True,
            "message": f"词库适用范围已调整并发布新裁定 {version_id}，{len(pending)} 条待签评估需核对重算",
            "version": self.version_public(saved),
            "applied_changes": applied,
            "pending_risk_results": pending,
            "recompute_endpoint": "/api/risk_result/recompute-pending",
        }

    # ------------------------------------------------------------------
    # 文本分类 / 证据
    # ------------------------------------------------------------------

    def analyze_readonly(self, text: str, version_id: str | None = None) -> dict[str, Any]:
        """在不写版本库的前提下裁定文本（供登记事务内挂证据使用）。"""
        version = self.peek_current_version() if version_id is None else (
            self.repo.get_version(version_id) or self.peek_current_version()
        )
        return evaluate_text(
            text,
            version.get("rules", []),
            version.get("scope_policy", POLICY_CONTEXT),
            version_id=version["version_id"],
            publisher=version.get("publisher"),
        )

    def analyze(self, text: str, version_id: str | None = None) -> dict[str, Any]:
        if version_id is None:
            version = self.ensure_current_version()
        else:
            version = self.repo.get_version(version_id) or self.ensure_current_version()
        analysis = evaluate_text(
            text,
            version.get("rules", []),
            version.get("scope_policy", POLICY_CONTEXT),
            version_id=version["version_id"],
            publisher=version.get("publisher"),
        )
        analysis["词库裁定"] = self.version_public(version)
        return analysis

    @staticmethod
    def _candidate_payload(analysis: dict[str, Any]) -> dict[str, Any]:
        return {
            "候选类型": "分句语境命中裁定",
            "ruling_version_id": analysis["词库裁定版本"],
            "scope_policy": analysis["适用范围策略"],
            "原文": analysis["原文"],
            "分句": analysis["分句"],
            "命中裁定": analysis["命中裁定"],
            "有效命中": analysis["有效命中"],
            "排除命中": analysis["排除命中"],
            "计分词": analysis["计分词"],
            "命中总数": analysis["命中总数"],
            "有效数": analysis["有效数"],
            "排除数": analysis["排除数"],
            "总分": analysis["总分"],
            "风险等级": analysis["风险等级"],
            "置信度": analysis["置信度"],
            "条款分类建议": analysis["条款分类建议"],
            "裁定摘要": analysis["裁定摘要"],
            "生成时间": now_iso(),
            "候选状态": "候选待签",
        }

    def create_candidate_for_clause(self, clause_entry: dict[str, Any]) -> dict[str, Any]:
        """条款登记提交后：按当前词库裁定生成风险评估候选并持久化。"""
        text = str(clause_entry.get("条款内容") or "")
        analysis = self.analyze(text)
        candidate = self._candidate_payload(analysis)

        with store.edit("risk_result"):
            rows = store.rows("risk_result")
            risk_id = max((int(r.get("id", 0) or 0) for r in rows), default=0) + 1
            row = {
                "id": risk_id,
                "评估编号": f"RISK-{risk_id:04d}",
                "条款编号": clause_entry.get("条款编号", ""),
                "风险等级": analysis["风险等级"],
                "置信度值": str(analysis["置信度"]),
                "负责人": clause_entry.get("负责人") or "审核者",
                "附注": analysis["裁定摘要"],
                "status": "待确认",
                "pending": True,
                "abnormal": analysis["风险等级"] == "高风险",
                "clause_id": clause_entry.get("id"),
                "条款原文": text,
                "candidate": candidate,
                "候选裁定": candidate,
                "ruling_version_id": analysis["词库裁定版本"],
                "裁定状态": "候选已生成，待签字",
                "candidate_stale": False,
                "签字记录": None,
                "sign_receipt_id": None,
                "conflict": None,
            }
            rows.append(row)

        # 回写条款：关联评估编号与完整裁定证据（独立事务，避免跨模块写锁）。
        with store.edit("clause"):
            clause_rows = store.rows("clause")
            clause_row = next(
                (r for r in clause_rows if r.get("id") == clause_entry.get("id")), None
            )
            if clause_row is not None:
                clause_row["关联风险评估id"] = risk_id
                clause_row["classification"] = analysis
                clause_row["裁定状态"] = "已完成分句命中裁定"
                if not str(clause_row.get("条款分类", "") or "").strip() or clause_row.get(
                    "条款分类"
                ) in ("待裁定", "条款抽取样例1"):
                    clause_row["条款分类"] = analysis["条款分类建议"]

        clause_entry["关联风险评估id"] = risk_id
        clause_entry["classification"] = analysis
        return store.find("risk_result", risk_id)  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # 核对证据与重算
    # ------------------------------------------------------------------

    def get_risk(self, risk_id: int) -> dict[str, Any] | None:
        return store.find("risk_result", risk_id)

    def evidence(self, risk_id: int) -> dict[str, Any]:
        row = self.get_risk(risk_id)
        if row is None:
            return {"ok": False, "message": f"风险评估 {risk_id} 不存在"}
        current = self.peek_current_version()
        text = row.get("条款原文") or (row.get("candidate") or {}).get("原文") or ""
        current_analysis = (
            self.analyze_readonly(text, current["version_id"]) if text else None
        )
        candidate = row.get("candidate") or row.get("候选裁定") or {}
        pinned = row.get("ruling_version_id") or candidate.get("ruling_version_id")
        return {
            "ok": True,
            "风险评估id": risk_id,
            "评估编号": row.get("评估编号"),
            "条款编号": row.get("条款编号"),
            "当前状态": row.get("status"),
            "裁定状态": row.get("裁定状态"),
            "候选版本": pinned,
            "当前词库版本": current["version_id"],
            "版本一致": pinned == current["version_id"],
            "候选裁定": candidate,
            "登记时冲突记录": row.get("conflict"),
            "当前可核对证据": current_analysis,
            "签字记录": row.get("签字记录"),
            "核对说明": (
                "当前证据按当前词库裁定版本计算，每处命中均带原文偏移与实际依据；"
                "若候选版本与当前版本不一致，签字将被拒绝，需重算或退回条款。"
            ),
        }

    def recompute(self, risk_id: int, *, actor: str = "审核者") -> dict[str, Any]:
        """按当前词库裁定重算仍待签的风险候选（已签字记录冻结，不覆盖）。"""
        current = self.ensure_current_version()
        with store.edit("risk_result"):
            row = store.find("risk_result", risk_id)
            if row is None:
                return {"ok": False, "message": f"风险评估 {risk_id} 不存在", "data": {"code": "NOT_FOUND"}}
            if row.get("status") == "已确认" and row.get("签字记录"):
                return {
                    "ok": False,
                    "message": "该评估已签字办结，当时判据与等级已冻结，不能重算；请打开签字记录追查。",
                    "entry": row,
                    "data": {"code": "SIGNED_FROZEN", "receipt": row.get("签字记录")},
                }
            text = row.get("条款原文") or (row.get("candidate") or {}).get("原文") or ""
            if not text:
                return {
                    "ok": False,
                    "message": "该评估缺少条款原文，无法重算；请从条款登记入口重新提交分类请求。",
                    "entry": row,
                    "data": {"code": "NO_SOURCE_TEXT", "return_to": "clause"},
                }
            analysis = evaluate_text(
                text,
                current["rules"],
                current.get("scope_policy", POLICY_CONTEXT),
                version_id=current["version_id"],
                publisher=current.get("publisher"),
            )
            candidate = self._candidate_payload(analysis)
            row["candidate"] = candidate
            row["候选裁定"] = candidate
            row["ruling_version_id"] = current["version_id"]
            row["风险等级"] = analysis["风险等级"]
            row["置信度值"] = str(analysis["置信度"])
            row["附注"] = analysis["裁定摘要"]
            row["裁定状态"] = "已按最新词库裁定重算，待签字"
            row["candidate_stale"] = False
            row["conflict"] = None
            row["abnormal"] = analysis["风险等级"] == "高风险"
            entry = dict(row)
        return {
            "ok": True,
            "message": f"已按词库 {current['version_id']} 重算：{analysis['裁定摘要']}",
            "entry": entry,
            "data": {"analysis": analysis, "version": self.version_public(current)},
        }

    def recompute_pending(self, *, actor: str = "审核者") -> dict[str, Any]:
        """词库适用范围调整后，批量重算所有仍待签字的风险结果。"""
        rows = store.rows("risk_result")
        ids = [
            int(r["id"])
            for r in rows
            if r.get("status") in ("草稿", "待确认") and not r.get("签字记录")
        ]
        results = [self.recompute(rid, actor=actor) for rid in ids]
        succeeded = [r for r in results if r.get("ok")]
        return {
            "ok": True,
            "message": f"已重算 {len(succeeded)}/{len(ids)} 条待签风险结果",
            "recomputed": [
                {"id": r["entry"]["id"], "评估编号": r["entry"].get("评估编号"),
                 "版本": r["data"]["version"]["version_id"], "风险等级": r["entry"].get("风险等级")}
                for r in succeeded
            ],
            "failed": [{"message": r.get("message")} for r in results if not r.get("ok")],
        }

    # ------------------------------------------------------------------
    # 签字 / 回执 / 冲突
    # ------------------------------------------------------------------

    def sign(self, risk_id: int, payload: Any = None) -> dict[str, Any]:
        """对风险评估候选执行签字；版本不一致时返回冲突与当前证据。"""
        requested_version = self._payload_field(payload, "ruling_version_id")
        signer = self._payload_field(payload, "signer") or "审核者"
        remark = self._payload_field(payload, "remark")

        # 版本读取/初始化放在业务事务之外，避免与 modules 写事务争抢锁。
        current = self.ensure_current_version()

        outcome: dict[str, Any] | None = None
        with store.edit("risk_result"):
            row = store.find("risk_result", risk_id)
            if row is None:
                return {"ok": False, "message": f"风险评估 {risk_id} 不存在或已归档",
                        "data": {"code": "NOT_FOUND"}}

            existing = row.get("签字记录")
            if row.get("status") == "已确认" and existing:
                outcome = {
                    "ok": True,
                    "message": f"该评估已签字，回执 {existing.get('回执编号')} 可随时核对",
                    "entry": dict(row),
                    "data": {"receipt": existing, "idempotent": True},
                }
            else:
                candidate = row.get("candidate") or row.get("候选裁定") or {}
                text = row.get("条款原文") or candidate.get("原文") or ""
                pin = requested_version or row.get("ruling_version_id") or candidate.get(
                    "ruling_version_id"
                )

                if not text:
                    outcome = {
                        "ok": False,
                        "message": "该评估没有条款原文与命中证据，无法签字；请从条款登记入口重新提交分类请求，或回到条款继续办理。",
                        "entry": dict(row),
                        "data": {"code": "NO_SOURCE_TEXT", "return_to_clause": True},
                    }
                elif pin and pin != current["version_id"]:
                    # 签字与候选裁定冲突：不得混用新旧计分，给出当前可核对证据。
                    fresh = evaluate_text(
                        text,
                        current["rules"],
                        current.get("scope_policy", POLICY_CONTEXT),
                        version_id=current["version_id"],
                        publisher=current.get("publisher"),
                    )
                    conflict = {
                        "code": "RULING_VERSION_CHANGED",
                        "冲突类型": "签字时词库适用范围已调整，候选裁定版本与当前词库裁定不一致",
                        "候选词库版本": pin,
                        "当前词库版本": current["version_id"],
                        "当前版本说明": current.get("change_note"),
                        "当前版本发布时间": current.get("published_at"),
                        "当前可核对证据": fresh,
                        "可核对命中裁定": fresh["命中裁定"],
                        "当前计分": {
                            "总分": fresh["总分"],
                            "风险等级": fresh["风险等级"],
                            "计分词": fresh["计分词"],
                            "有效数": fresh["有效数"],
                            "排除数": fresh["排除数"],
                        },
                        "处理选项": [
                            {
                                "action": "recompute",
                                "method": "POST",
                                "endpoint": f"/api/risk_result/{risk_id}/recompute",
                                "label": "按当前词库重算候选，取得一套可核对的新证据后再签字",
                            },
                            {
                                "action": "return_to_clause",
                                "method": "POST",
                                "endpoint": "/api/clause",
                                "label": "回到条款登记/抽取入口继续办理该条约定",
                            },
                        ],
                        "计分纪律": "一次签字只能采用同一词库裁定版本的计分，禁止同时采用更新前后的计分。",
                    }
                    row["裁定状态"] = "签字冲突：词库版本已变更，待核对"
                    row["conflict"] = conflict
                    row["candidate_stale"] = True
                    row["abnormal"] = True
                    outcome = {
                        "ok": False,
                        "message": (
                            f"签字与候选裁定发生冲突：候选按词库 {pin} 计分，"
                            f"本条适用词库已调整为 {current['version_id']}。"
                            f"请核对返回的当前可核对证据后重算，或回到该条继续办理；"
                            f"不能同时采用更新前后的计分。"
                        ),
                        "entry": dict(row),
                        "data": conflict,
                    }
                else:
                    analysis = evaluate_text(
                        text,
                        current["rules"],
                        current.get("scope_policy", POLICY_CONTEXT),
                        version_id=current["version_id"],
                        publisher=current.get("publisher"),
                    )
                    receipt_id = (
                        f"SIGN-R{risk_id:04d}-V{current['version_no']:04d}-"
                        f"{datetime_now_tag()}"
                    )
                    receipt = {
                        "回执编号": receipt_id,
                        "receipt_id": receipt_id,
                        "风险评估id": risk_id,
                        "评估编号": row.get("评估编号"),
                        "条款编号": row.get("条款编号"),
                        "clause_id": row.get("clause_id"),
                        "签字人": signer,
                        "签字时间": now_iso(),
                        "备注": remark or "",
                        "词库裁定版本": current["version_id"],
                        "词库版本号": current["version_no"],
                        "适用范围策略": current.get("scope_policy", POLICY_CONTEXT),
                        "词库调整说明": current.get("change_note"),
                        "原文": text,
                        "命中裁定": analysis["命中裁定"],
                        "有效命中": analysis["有效命中"],
                        "排除命中": analysis["排除命中"],
                        "计分词": analysis["计分词"],
                        "总分": analysis["总分"],
                        "风险等级": analysis["风险等级"],
                        "置信度": analysis["置信度"],
                        "当时等级": analysis["风险等级"],
                        "当时总分": analysis["总分"],
                        "判据组": [
                            {
                                "裁定编号": h["裁定编号"],
                                "关键词": h["关键词"],
                                "规则编号": h["规则编号"],
                                "有效性": h["有效性"],
                                "语境方向": h["语境方向"],
                                "辖制词": h["辖制词"],
                                "命中上下文": h["命中上下文"],
                                "分句序号": h["分句序号"],
                                "分句原文": h["分句原文"],
                                "起始偏移": h["起始偏移"],
                                "结束偏移": h["结束偏移"],
                                "计入分值": h["计入分值"],
                                "裁定理由": h["裁定理由"],
                                "实际依据": h["实际依据"],
                            }
                            for h in analysis["命中裁定"]
                        ],
                        "办结依据": {
                            "依据组名称": (
                                f"词库裁定 {current['version_id']}"
                                f"（{current.get('change_note') or '分句语境命中规则'}）"
                            ),
                            "词库裁定版本": current["version_id"],
                            "适用范围策略": current.get("scope_policy", POLICY_CONTEXT),
                            "规则快照": current.get("rules", []),
                            "计分口径": "仅有效命中参与计分；免责覆盖限于所在分句，不跨越下一个约定。",
                        },
                        "状态": "已签字",
                    }
                    candidate = self._candidate_payload(analysis)
                    row["status"] = "已确认"
                    row["pending"] = False
                    row["abnormal"] = False
                    row["签字记录"] = receipt
                    row["sign_receipt_id"] = receipt_id
                    row["candidate"] = candidate
                    row["候选裁定"] = candidate
                    row["ruling_version_id"] = current["version_id"]
                    row["风险等级"] = analysis["风险等级"]
                    row["置信度值"] = str(analysis["置信度"])
                    row["附注"] = analysis["裁定摘要"]
                    row["裁定状态"] = "已签字（回执已留存，判据冻结）"
                    row["conflict"] = None
                    outcome = {
                        "ok": True,
                        "message": (
                            f"评估「{row.get('评估编号')}」签字完成，签字回执 {receipt_id} 已留存："
                            f"{analysis['裁定摘要']}"
                        ),
                        "entry": dict(row),
                        "data": {"receipt": receipt},
                    }

        # 事务提交后再归档回执（独立表），失败不影响主记录中的回执快照。
        if outcome is not None and outcome.get("ok") and outcome.get("data", {}).get("receipt"):
            try:
                self.repo.insert_receipt(outcome["data"]["receipt"])
            except Exception:  # pragma: no cover - 归档失败不应阻断签字
                logger.exception("签字回执归档失败 risk_id=%s", risk_id)
        return outcome  # type: ignore[return-value]

    def signature(self, risk_id: int) -> dict[str, Any] | None:
        row = self.get_risk(risk_id)
        if row is not None and row.get("签字记录"):
            return row["签字记录"]
        return self.repo.get_receipt(risk_id)

    @staticmethod
    def _payload_field(payload: Any, name: str) -> Any:
        if payload is None:
            return None
        if isinstance(payload, dict):
            return payload.get(name)
        return getattr(payload, name, None)


def datetime_now_tag() -> str:
    from datetime import datetime

    return datetime.now().strftime("%H%M%S")


risk_ruling = RiskRulingService()
