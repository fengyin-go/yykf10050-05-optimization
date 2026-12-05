"""业务路由汇总：风险命中裁定专用路由优先注册，通用资源路由兜底。

注意：通用资源路由含有 ``GET /api/{module}`` 单段通配，会抢先匹配
``/api/keyword-rulings`` 这类单段专用路径，因此专用路由必须排在前面。
"""
from __future__ import annotations

from app.routers import resource, risk_ruling

ROUTERS = [risk_ruling, resource]
