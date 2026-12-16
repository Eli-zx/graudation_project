"""FastAPI 应用入口：生命周期日志配置、全局异常处理、中间件与健康检查。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middleware import AccessLogMiddleware, RequestIdMiddleware
from app.infrastructure.db.session import dispose_engine
from app.infrastructure.storage.minio_storage import MinioStorage


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        setup_logging(app_settings)
        storage = MinioStorage(
            endpoint=app_settings.minio_endpoint,
            access_key=app_settings.minio_root_user,
            secret_key=app_settings.minio_root_password,
            bucket=app_settings.minio_bucket,
            secure=app_settings.minio_secure,
        )
        await storage.ensure_bucket()
        try:
            yield
        finally:
            await dispose_engine()

    app = FastAPI(
        title=app_settings.app_name,
        version="0.1.0",
        docs_url="/docs" if app_settings.environment != "production" else None,
        lifespan=lifespan,
    )

    register_exception_handlers(app)

    # add_middleware 后添加的位于外层：CORS(最外) → RequestId → AccessLog(最内)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id"],
    )

    app.include_router(api_router, prefix="/api/v1")

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
