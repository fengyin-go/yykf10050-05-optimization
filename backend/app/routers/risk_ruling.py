"""风险命中裁定接口：分类核对、词库版本/适用范围调整、证据、重算与签字回执。

这些接口与通用资源路由共用同一套 store 和领域服务；场景中的关键动作也都
能通过既有登记入口（POST /api/clause）和既有动作入口
（POST /api/risk_result/{id}/actions，action=评估确认）完成。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.services.risk_ruling import risk_ruling

router = APIRouter(prefix="/api", tags=["风险命中裁定"])


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def _extract_text(body: dict[str, Any]) -> str:
    for key in ("text", "content", "条款内容", "clause_text", "原文", "条款原文"):
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return value
    values = body.get("values")
    if isinstance(values, dict):
        for key in ("条款内容", "text", "content", "条款原文"):
            value = values.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return ""


# ---------------------------------------------------------------------------
# 分类裁定（可直接对任意原文发起，也可由条款登记入口自动触发）
# ---------------------------------------------------------------------------

@router.post("/risk-rulings/analyze")
async def analyze_text(request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    text = _extract_text(body)
    if not text.strip():
        raise HTTPException(status_code=400, detail="缺少待裁定的条款原文（text / 条款内容）")
    version_id = body.get("ruling_version_id") or body.get("词库裁定版本")
    analysis = risk_ruling.analyze(text, str(version_id) if version_id else None)
    return {"ok": True, **analysis}


@router.post("/clause/classify")
async def classify_clause_text(request: Request) -> dict[str, Any]:
    """与现有登记入口等价的分类请求入口：提交原文即返回命中裁定。"""
    return await analyze_text(request)


@router.post("/clause/{clause_id}/classify")
def classify_existing_clause(clause_id: int) -> dict[str, Any]:
    from app.store import store

    clause = store.find("clause", clause_id)
    if clause is None:
        raise HTTPException(status_code=404, detail=f"条款 {clause_id} 不存在或已归档")
    text = str(clause.get("条款内容") or "")
    analysis = risk_ruling.analyze(text)
    return {"ok": True, "clause_id": clause_id, "条款编号": clause.get("条款编号"), **analysis}


# ---------------------------------------------------------------------------
# 词库裁定版本与适用范围调整
# ---------------------------------------------------------------------------

@router.get("/keyword-rulings")
def list_keyword_rulings() -> dict[str, Any]:
    versions = risk_ruling.list_versions()
    current = next((v for v in versions if v.get("is_current")), versions[-1] if versions else None)
    return {"ok": True, "current": current, "versions": versions}


@router.get("/keyword-rulings/{version_id}")
def get_keyword_ruling(version_id: str) -> dict[str, Any]:
    version = risk_ruling.get_version(version_id)
    if version is None:
        raise HTTPException(status_code=404, detail=f"词库裁定版本 {version_id} 不存在")
    return {"ok": True, "version": version}


@router.post("/keyword-rulings/scope")
async def change_keyword_scope(request: Request) -> dict[str, Any]:
    """调整词库适用范围并发布新的词库裁定版本。

    body 示例：
    {"publisher": "审核者", "change_note": "赔偿改为全条款子串命中",
     "scope_policy": "clause_context",
     "changes": [{"关键词": "赔偿", "适用范围": "全条款子串命中", "风险权重": 5}]}
    """
    body = await _json_body(request)
    changes = body.get("changes")
    if changes is not None and not isinstance(changes, list):
        raise HTTPException(status_code=400, detail="changes 必须是规则调整数组")
    result = risk_ruling.publish_scope_change(
        scope_policy=body.get("scope_policy") or body.get("适用范围策略"),
        changes=changes,
        publisher=str(body.get("publisher") or body.get("发布人") or "审核者"),
        change_note=str(body.get("change_note") or body.get("调整说明") or ""),
    )
    return result


@router.post("/keyword/{keyword_id}/scope")
async def change_keyword_rule_scope(keyword_id: int, request: Request) -> dict[str, Any]:
    """资源式别名：调整单个关键词的适用范围并发布新版本。"""
    body = await _json_body(request)
    scope = body.get("适用范围") or body.get("scope") or body.get("scope_policy")
    change: dict[str, Any] = {"id": keyword_id}
    if scope:
        change["适用范围"] = scope
    for field in ("风险权重", "匹配模式", "所属类别", "启用"):
        if field in body:
            change[field] = body[field]
    return risk_ruling.publish_scope_change(
        scope_policy=body.get("scope_policy"),
        changes=[change],
        publisher=str(body.get("publisher") or "审核者"),
        change_note=str(body.get("change_note") or f"调整关键词 {keyword_id} 的适用范围"),
    )


# ---------------------------------------------------------------------------
# 风险评估：证据核对、重算、签字、签字记录
# ---------------------------------------------------------------------------

@router.get("/risk_result/{risk_id}/evidence")
def risk_evidence(risk_id: int) -> dict[str, Any]:
    return risk_ruling.evidence(risk_id)


@router.post("/risk_result/recompute-pending")
def recompute_pending() -> dict[str, Any]:
    return risk_ruling.recompute_pending()


@router.post("/risk_result/{risk_id}/recompute")
def recompute_risk(risk_id: int, request: Request) -> dict[str, Any]:
    return risk_ruling.recompute(risk_id)


@router.post("/risk_result/{risk_id}/sign")
async def sign_risk(risk_id: int, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    outcome = risk_ruling.sign(risk_id, body or None)
    return outcome


@router.get("/risk_result/{risk_id}/signature")
def get_signature(risk_id: int) -> dict[str, Any]:
    receipt = risk_ruling.signature(risk_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"风险评估 {risk_id} 尚未签字，无签字记录")
    return {"ok": True, "signature": receipt}
