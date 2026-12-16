"""API v1 路由聚合。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.archives import router as archives_router
from app.api.v1.audit import router as audit_router
from app.api.v1.auth import router as auth_router
from app.api.v1.customers import router as customers_router
from app.api.v1.permissions import router as permissions_router
from app.api.v1.policies import router as policies_router
from app.api.v1.products import router as products_router
from app.api.v1.roles import router as roles_router
from app.api.v1.stats import router as stats_router
from app.api.v1.users import router as users_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(roles_router)
api_router.include_router(permissions_router)
api_router.include_router(products_router)
api_router.include_router(customers_router)
api_router.include_router(policies_router)
api_router.include_router(archives_router)
api_router.include_router(stats_router)
api_router.include_router(audit_router)
