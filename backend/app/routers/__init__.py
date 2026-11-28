"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource

ROUTERS = [resource]

# 子路由（委外清单等）需在通用 /{module} 路由之前注册，避免动态路径抢匹配。
SUB_ROUTERS = [resource.subcontract_router]
