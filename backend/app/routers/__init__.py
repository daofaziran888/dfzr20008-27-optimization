"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import business, mental_filing, resource

# mental_filing 含固定前缀 /api/mental-filing，必须在通配 /api/{module}
# 的 resource 之前注册，否则列表/子路径会被资源路由抢先匹配。
ROUTERS = [mental_filing, resource, business]
