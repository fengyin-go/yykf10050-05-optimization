"""词库裁定版本与签字回执的持久化。

词库“适用范围”每次调整都发布一个不可变的词库裁定版本（规则快照 + 策略），
风险候选与签字回执只引用某个版本；旧签字据此永久保留当时的两处判据和等级，
不受后续词库调整影响。表建在业务仓库同一个 sqlite 文件中，与 modules 表
互不干扰。
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import json
import sqlite3
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class RulingRepository:
    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS keyword_ruling_versions (
                    version_id TEXT PRIMARY KEY,
                    version_no INTEGER NOT NULL,
                    published_at TEXT NOT NULL,
                    publisher TEXT,
                    change_note TEXT,
                    scope_policy TEXT NOT NULL,
                    rules_json TEXT NOT NULL,
                    is_current INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS sign_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    risk_result_id INTEGER NOT NULL,
                    risk_code TEXT,
                    clause_no TEXT,
                    clause_id INTEGER,
                    signed_at TEXT NOT NULL,
                    signer TEXT,
                    ruling_version_id TEXT NOT NULL,
                    scope_policy TEXT,
                    original_text TEXT,
                    analysis_json TEXT NOT NULL,
                    score REAL,
                    level TEXT,
                    outcome_json TEXT
                )
                """
            )

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    # ---- 词库裁定版本 -----------------------------------------------------

    @staticmethod
    def _row_to_version(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "version_id": row["version_id"],
            "version_no": row["version_no"],
            "published_at": row["published_at"],
            "publisher": row["publisher"],
            "change_note": row["change_note"],
            "scope_policy": row["scope_policy"],
            "rules": json.loads(row["rules_json"] or "[]"),
            "is_current": bool(row["is_current"]),
        }

    def list_versions(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT * FROM keyword_ruling_versions ORDER BY version_no ASC"
            ).fetchall()
            return [self._row_to_version(row) for row in rows]

    def get_version(self, version_id: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT * FROM keyword_ruling_versions WHERE version_id=?",
                (version_id,),
            ).fetchone()
            return self._row_to_version(row) if row else None

    def current_version(self) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT * FROM keyword_ruling_versions WHERE is_current=1 "
                "ORDER BY version_no DESC LIMIT 1"
            ).fetchone()
            if row:
                return self._row_to_version(row)
            row = db.execute(
                "SELECT * FROM keyword_ruling_versions ORDER BY version_no DESC LIMIT 1"
            ).fetchone()
            return self._row_to_version(row) if row else None

    def next_version_no(self) -> int:
        versions = self.list_versions()
        return max((v["version_no"] for v in versions), default=0) + 1

    def insert_version(self, version: dict[str, Any]) -> dict[str, Any]:
        """写入新版本并把旧当前版本置为非当前（版本快照不可变）。"""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE keyword_ruling_versions SET is_current=0")
            db.execute(
                "INSERT INTO keyword_ruling_versions "
                "(version_id, version_no, published_at, publisher, change_note, "
                " scope_policy, rules_json, is_current) VALUES (?,?,?,?,?,?,?,1)",
                (
                    version["version_id"],
                    int(version["version_no"]),
                    version.get("published_at") or now_iso(),
                    version.get("publisher"),
                    version.get("change_note"),
                    version.get("scope_policy", "clause_context"),
                    json.dumps(version.get("rules", []), ensure_ascii=False),
                ),
            )
        return self.get_version(version["version_id"])  # type: ignore[return-value]

    # ---- 签字回执 ---------------------------------------------------------

    def insert_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO sign_receipts "
                "(receipt_id, risk_result_id, risk_code, clause_no, clause_id, "
                " signed_at, signer, ruling_version_id, scope_policy, original_text, "
                " analysis_json, score, level, outcome_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    receipt["回执编号"],
                    int(receipt["风险评估id"]),
                    receipt.get("评估编号"),
                    receipt.get("条款编号"),
                    receipt.get("clause_id"),
                    receipt.get("签字时间") or now_iso(),
                    receipt.get("签字人"),
                    receipt["词库裁定版本"],
                    receipt.get("适用范围策略"),
                    receipt.get("原文"),
                    json.dumps(receipt.get("analysis", {}), ensure_ascii=False),
                    float(receipt.get("总分", 0) or 0),
                    receipt.get("风险等级"),
                    json.dumps(receipt, ensure_ascii=False),
                ),
            )
        return receipt

    def get_receipt(self, risk_result_id: int) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT outcome_json FROM sign_receipts WHERE risk_result_id=? "
                "ORDER BY signed_at DESC LIMIT 1",
                (int(risk_result_id),),
            ).fetchone()
            return json.loads(row[0]) if row and row[0] else None

    def list_receipts(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT outcome_json FROM sign_receipts ORDER BY signed_at DESC"
            ).fetchall()
            return [json.loads(row[0]) for row in rows if row[0]]
