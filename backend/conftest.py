"""pytest 会话级隔离：未显式指定 WORKBENCH_DB 时，为本次测试会话分配
独立的临时 sqlite 业务库，避免测试写入工作区 ``backend/runtime``。

外部验收脚本若已设置 WORKBENCH_DB（例如对接已启动的服务或固定库），
本文件尊重该配置，不覆盖。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

if not os.environ.get("WORKBENCH_DB"):
    _session_db = Path(tempfile.mkdtemp(prefix="contract-review-pytest-")) / "workbench.sqlite3"
    os.environ["WORKBENCH_DB"] = str(_session_db)
