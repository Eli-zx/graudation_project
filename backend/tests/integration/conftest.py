"""集成测试夹具：真实 MySQL 测试库 insurance_archive_test。

- 测试库连接串从仓库根 `.env` 的 DATABASE_URL 派生（仅把库名替换为
  insurance_archive_test），通过环境变量覆盖，供应用 Session 与 Alembic 使用；
- 会话级执行 alembic upgrade head；每个用例前清空全部业务表；
- 真实的开发库 insurance_archive 不会被改动。
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

_TEST_DB = "insurance_archive_test"
_REPO_ROOT = Path(__file__).resolve().parents[3]
_BACKEND_DIR = _REPO_ROOT / "backend"


def _build_test_database_url() -> str:
    raw: str | None = None
    env_file = _REPO_ROOT / ".env"
    if env_file.exists():
        raw = dotenv_values(env_file).get("DATABASE_URL")
    if not raw:
        raw = os.environ.get("DATABASE_URL")
    if not raw:
        raise RuntimeError("缺少 DATABASE_URL，无法运行集成测试（请先配置仓库根目录 .env）")
    url = make_url(raw).set(database=_TEST_DB)
    return url.render_as_string(hide_password=False)


TEST_DATABASE_URL = _build_test_database_url()
# 必须在导入应用模块前覆盖，保证 Session / Settings 指向测试库
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

from alembic.config import Config  # noqa: E402

from alembic import command  # noqa: E402

# 若采集顺序中单元测试已先触发 get_settings()，清掉缓存以应用测试库配置
from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

# 清表顺序：先子表后父表（同时关闭外键检查，保证稳妥）
TABLES = (
    "archive_status_logs",
    "audit_logs",
    "contract_archives",
    "policies",
    "customers",
    "insurance_products",
    "role_permissions",
    "user_roles",
    "users",
    "permissions",
    "roles",
)


def alembic_config() -> Config:
    cfg = Config(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    return cfg


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    command.upgrade(alembic_config(), "head")
    yield


@pytest.fixture(autouse=True)
async def dispose_app_engine() -> AsyncIterator[None]:
    """应用会话引擎的连接绑定事件循环，每个用例结束释放，避免跨事件循环复用连接。"""
    yield
    from app.infrastructure.db.session import dispose_engine

    await dispose_engine()


@pytest.fixture
async def db_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
async def clean_tables(db_engine: AsyncEngine) -> AsyncIterator[None]:
    async with db_engine.begin() as conn:
        await conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in TABLES:
            await conn.execute(text(f"TRUNCATE TABLE {table}"))
        await conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    yield


@pytest.fixture
async def session(
    db_engine: AsyncEngine, clean_tables: None
) -> AsyncIterator[AsyncSession]:
    maker = async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        yield s
