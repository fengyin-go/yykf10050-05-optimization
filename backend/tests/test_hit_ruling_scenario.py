"""S11 验收场景：分句语境关键词命中规则 + 词库适用范围版本化 + 签字冲突与旧回执追溯。

覆盖题面给出的完整办理链：
1. 输入「一般情况免赔偿但故意违约仍须赔偿」：前一个“赔偿”被免责分句排除，
   后一个“赔偿”在明确承担分句中有效；
2. 把免责限制移到后一分句，经现有登记入口（POST /api/clause）重新提交分类，
   两处命中有效性随之互换；
3. 签字前调整本条词库适用范围并发布新版本，旧候选签字返回版本冲突与一套
   可核对证据，不能混用新旧计分；重算后再签字取得回执；
4. 之前已签的原文，其签字记录仍能打开原来的两处判据和当时等级。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# 测试使用独立 sqlite 仓库，必须在导入 app 之前设置。
_TEST_DB = Path(tempfile.mkdtemp(prefix="s11-accept-")) / "workbench.sqlite3"
os.environ.setdefault("WORKBENCH_DB", str(_TEST_DB))

import pytest  # noqa: E402

httpx = pytest.importorskip("httpx")  # TestClient 依赖 httpx

from fastapi.testclient import TestClient  # noqa: E402

from app.domain.hit_rules import evaluate_text  # noqa: E402
from app.main import app  # noqa: E402


TEXT_A = "一般情况免赔偿但故意违约仍须赔偿"
TEXT_B = "一般情况仍须赔偿但故意违约免赔偿"

RULES = [
    {"规则编号": "KW-R-001", "关键词": "赔偿", "风险权重": 5, "匹配模式": "子串",
     "所属类别": "担保赔偿", "适用范围": "分句语境裁定", "启用": True},
]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _register_clause(client: TestClient, code: str, text: str, category: str = "担保条款") -> dict:
    resp = client.post(
        "/api/clause",
        json={"values": {
            "条款编号": code,
            "条款内容": text,
            "条款分类": category,
            "关联合同": "CONT-S11",
            "负责人": "审核员",
            "附注": "S11 场景",
        }},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True, body
    return body["entry"]


def _risk(client: TestClient, risk_id: int) -> dict:
    resp = client.get(f"/api/risk_result/{risk_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_engine_rules_match_spec_fixture():
    """纯引擎：题面原句前一个赔偿排除、后一个赔偿有效。"""
    result = evaluate_text(TEXT_A, RULES, "clause_context", version_id="KWV-0001")
    rulings = result["命中裁定"]
    assert len(rulings) == 2
    first, second = rulings
    assert (first["关键词"], first["命中上下文"], first["有效性"]) == ("赔偿", "免赔偿", "排除")
    assert (second["关键词"], second["命中上下文"], second["有效性"]) == ("赔偿", "仍须赔偿", "有效")
    assert first["是否计分"] is False and second["是否计分"] is True
    assert result["总分"] == 5 and result["风险等级"] == "中风险"
    # 每处裁定都能回到原文偏移与实际依据
    assert TEXT_A[first["起始偏移"]:first["结束偏移"]] == "赔偿"
    assert TEXT_A[second["起始偏移"]:second["结束偏移"]] == "赔偿"
    assert first["实际依据"]["词库裁定版本"] == "KWV-0001"
    assert first["实际依据"]["关键词规则快照"]["规则编号"] == "KW-R-001"


def test_moving_exemption_swaps_hit_validity():
    """免责限制移到后一分句后，两处命中有效性互换。"""
    result = evaluate_text(TEXT_B, RULES, "clause_context", version_id="KWV-0001")
    assert [h["有效性"] for h in result["命中裁定"]] == ["有效", "排除"]
    assert result["命中裁定"][0]["命中上下文"] == "仍须赔偿"
    assert result["命中裁定"][1]["命中上下文"] == "免赔偿"


def test_full_scenario_http(client: TestClient):
    # 健康检查与词库初始版本
    health = client.get("/api/health").json()
    assert health["ok"] is True
    versions = client.get("/api/keyword-rulings").json()
    assert versions["current"]["version_id"] == "KWV-0001"
    assert any(r["关键词"] == "赔偿" for r in versions["current"]["rules"])

    # ---- 1) 现有登记入口提交原句 A，自动分类并生成候选 ----
    clause_a = _register_clause(client, "CLAU-S11-A", TEXT_A)
    risk_a_id = clause_a["关联风险评估id"]
    assert risk_a_id
    risk_a = _risk(client, risk_a_id)
    assert risk_a["status"] == "待确认"
    assert risk_a["ruling_version_id"] == "KWV-0001"
    hits_a = risk_a["candidate"]["命中裁定"]
    assert [(h["命中上下文"], h["有效性"]) for h in hits_a] == [
        ("免赔偿", "排除"), ("仍须赔偿", "有效")]
    assert risk_a["风险等级"] == "中风险"

    # ---- 2) A 先签字办结，留下当时判据与等级 ----
    sign_a = client.post(
        f"/api/risk_result/{risk_a_id}/actions",
        json={"action": "评估确认", "signer": "审核员"},
    ).json()
    assert sign_a["ok"] is True, sign_a
    receipt_a = sign_a["data"]["receipt"]
    assert receipt_a["词库裁定版本"] == "KWV-0001"
    assert receipt_a["当时等级"] == "中风险"
    assert [(h["命中上下文"], h["有效性"]) for h in receipt_a["判据组"]] == [
        ("免赔偿", "排除"), ("仍须赔偿", "有效")]
    assert client.get(f"/api/risk_result/{risk_a_id}").json()["status"] == "已确认"

    # ---- 3) 把免责限制移到后一分句，从同一登记入口重新提交 ----
    clause_b = _register_clause(client, "CLAU-S11-B", TEXT_B)
    risk_b_id = clause_b["关联风险评估id"]
    risk_b = _risk(client, risk_b_id)
    hits_b = risk_b["candidate"]["命中裁定"]
    assert [(h["命中上下文"], h["有效性"]) for h in hits_b] == [
        ("仍须赔偿", "有效"), ("免赔偿", "排除")]
    assert risk_b["ruling_version_id"] == "KWV-0001"

    # ---- 4) 签字回执返回前，审核者调整本条词库适用范围 -> 新版本 ----
    scope_resp = client.post("/api/keyword-rulings/scope", json={
        "publisher": "审核者",
        "change_note": "赔偿适用范围调整为全条款子串命中",
        "changes": [{"关键词": "赔偿", "适用范围": "全条款子串命中", "风险权重": 5}],
    }).json()
    assert scope_resp["ok"] is True
    new_version = scope_resp["version"]["version_id"]
    assert new_version == "KWV-0002"
    pending_ids = {p["id"] for p in scope_resp["pending_risk_results"]}
    assert risk_b_id in pending_ids

    # ---- 5) 用旧候选签字 -> 冲突，返回一套当前可核对证据 ----
    conflict = client.post(
        f"/api/risk_result/{risk_b_id}/actions",
        json={"action": "评估确认", "signer": "审核员"},
    ).json()
    assert conflict["ok"] is False
    data = conflict["data"]
    assert data["code"] == "RULING_VERSION_CHANGED"
    assert data["候选词库版本"] == "KWV-0001"
    assert data["当前词库版本"] == "KWV-0002"
    current_hits = data["当前可核对证据"]["命中裁定"]
    # 新范围下两处子串都计分：不能再沿用旧版“一排除一有效”的混合结论
    assert [h["有效性"] for h in current_hits] == ["有效", "有效"]
    assert data["当前计分"]["总分"] == 10.0
    assert data["当前计分"]["风险等级"] == "高风险"
    options = {opt["action"] for opt in data["处理选项"]}
    assert {"recompute", "return_to_clause"} <= options
    # 冲突后评估仍待签，没有被写成已确认
    assert _risk(client, risk_b_id)["status"] == "待确认"

    # 证据核对接口同样给出可核对证据与版本不一致标记
    evidence = client.get(f"/api/risk_result/{risk_b_id}/evidence").json()
    assert evidence["ok"] is True and evidence["版本一致"] is False
    assert evidence["当前可核对证据"]["词库裁定版本"] == "KWV-0002"

    # ---- 6) 按新词库重算仍待签结果，再签字取得回执 ----
    recompute = client.post(f"/api/risk_result/{risk_b_id}/recompute").json()
    assert recompute["ok"] is True, recompute
    assert recompute["entry"]["ruling_version_id"] == "KWV-0002"
    assert recompute["entry"]["风险等级"] == "高风险"

    sign_b = client.post(
        f"/api/risk_result/{risk_b_id}/sign", json={"signer": "审核员"}
    ).json()
    assert sign_b["ok"] is True, sign_b
    receipt_b = sign_b["data"]["receipt"]
    assert receipt_b["词库裁定版本"] == "KWV-0002"
    assert receipt_b["当时等级"] == "高风险"
    assert [h["有效性"] for h in receipt_b["判据组"]] == ["有效", "有效"]

    # 重复签字幂等返回原回执
    again = client.post(f"/api/risk_result/{risk_b_id}/sign", json={}).json()
    assert again["ok"] is True and again["data"].get("idempotent") is True

    # ---- 7) 旧签字 A 仍能打开原来的两处判据和当时等级 ----
    old_sig = client.get(f"/api/risk_result/{risk_a_id}/signature").json()["signature"]
    assert old_sig["词库裁定版本"] == "KWV-0001"
    assert old_sig["当时等级"] == "中风险"
    assert [(h["命中上下文"], h["有效性"], h["计入分值"]) for h in old_sig["判据组"]] == [
        ("免赔偿", "排除", 0.0), ("仍须赔偿", "有效", 5.0)]
    for criterion in old_sig["判据组"]:
        assert criterion["起始偏移"] >= 0
        assert criterion["实际依据"]["词库裁定版本"] == "KWV-0001"

    # 旧版本裁定快照可归档查阅，赔偿在 v1 仍是分句语境范围
    v1 = client.get("/api/keyword-rulings/KWV-0001").json()["version"]
    v2 = client.get("/api/keyword-rulings/KWV-0002").json()["version"]
    scope_v1 = [r["适用范围"] for r in v1["rules"] if r["关键词"] == "赔偿"][0]
    scope_v2 = [r["适用范围"] for r in v2["rules"] if r["关键词"] == "赔偿"][0]
    assert scope_v1 == "分句语境裁定"
    assert scope_v2 == "全条款子串命中"

    # 已签字的 A 不允许被重算覆盖（冻结）
    frozen = client.post(f"/api/risk_result/{risk_a_id}/recompute").json()
    assert frozen["ok"] is False and frozen["data"]["code"] == "SIGNED_FROZEN"


def test_analyze_endpoint_direct(client: TestClient):
    # 显式钉住初始分句语境版本，避免受其他用例发布的新版本影响
    resp = client.post(
        "/api/risk-rulings/analyze",
        json={"text": TEXT_A, "ruling_version_id": "KWV-0001"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["词库裁定版本"] == "KWV-0001"
    assert body["排除数"] == 1 and body["有效数"] == 1
    # 兼容“条款内容”字段与现有分类别名入口
    resp2 = client.post(
        "/api/clause/classify",
        json={"条款内容": TEXT_B, "ruling_version_id": "KWV-0001"},
    )
    assert resp2.status_code == 200
    assert [h["有效性"] for h in resp2.json()["命中裁定"]] == ["有效", "排除"]


def test_generic_update_publishes_ruling_and_minimal_registration(client: TestClient):
    # 只提交原文也能从现有登记入口登记：编号/分类自动补全并生成候选。
    # 注意：本用例排在完整场景之后，当前词库可能已演进，故按当前版本核对结论。
    current_before = client.get("/api/keyword-rulings").json()["current"]
    comp_scope = [r["适用范围"] for r in current_before["rules"] if r["关键词"] == "赔偿"][0]
    expected = ["有效", "有效"] if comp_scope == "全条款子串命中" else ["排除", "有效"]

    resp = client.post("/api/clause", json={"values": {"条款内容": TEXT_A}})
    assert resp.status_code == 200 and resp.json()["ok"] is True
    clause = resp.json()["entry"]
    assert clause["条款编号"].startswith("CLAU-")
    assert clause["关联风险评估id"]
    risk = client.get(f"/api/risk_result/{clause['关联风险评估id']}").json()
    assert [h["有效性"] for h in risk["candidate"]["命中裁定"]] == expected
    assert risk["ruling_version_id"] == current_before["version_id"]

    # 通用 PUT 更新关键词“适用范围”也会发布新的词库裁定版本
    put = client.put("/api/keyword/2", json={"values": {"适用范围": "仅明确承担"}})
    assert put.status_code == 200 and put.json()["ok"] is True, put.text
    versions = client.get("/api/keyword-rulings").json()
    current = versions["current"]
    assert current["version_id"] == "KWV-0003"
    scope = [r["适用范围"] for r in current["rules"] if r["关键词"] == "违约金"][0]
    assert scope == "仅明确承担"
    # PATCH 别名同样可用
    patch = client.patch("/api/keyword/3", json={"values": {"风险权重": 9}})
    assert patch.json()["ok"] is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
