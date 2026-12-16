"""初始迁移验收：11 张表、约束与索引、可回滚、与 ORM 模型一致。"""

from __future__ import annotations

import asyncio

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from alembic import command
from app.infrastructure.db.base import Base
from tests.integration.conftest import alembic_config

EXPECTED_TABLES = {
    "users",
    "roles",
    "permissions",
    "user_roles",
    "role_permissions",
    "customers",
    "insurance_products",
    "policies",
    "contract_archives",
    "archive_status_logs",
    "audit_logs",
}


async def _table_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        names = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names())
    return set(names)


async def test_upgrade_creates_all_eleven_tables(db_engine: AsyncEngine) -> None:
    tables = await _table_names(db_engine)

    assert EXPECTED_TABLES <= tables
    assert "alembic_version" in tables


async def test_unique_constraints_and_indexes(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as conn:

        def _inspect(sync_conn) -> dict[str, object]:
            inspector = inspect(sync_conn)
            uniques = {
                table: inspector.get_unique_constraints(table)
                for table in (
                    "users",
                    "roles",
                    "permissions",
                    "customers",
                    "insurance_products",
                    "policies",
                    "contract_archives",
                )
            }
            indexes = {
                table: inspector.get_indexes(table)
                for table in ("users", "customers", "policies", "contract_archives", "audit_logs")
            }
            pk = {
                table: inspector.get_pk_constraint(table)["constrained_columns"]
                for table in ("user_roles", "role_permissions")
            }
            return {"uniques": uniques, "indexes": indexes, "pk": pk}

        meta = await conn.run_sync(_inspect)

    uniques = meta["uniques"]
    assert isinstance(uniques, dict)
    assert {"name": "uk_users_username"} in [
        {"name": c["name"]} for c in uniques["users"]
    ]
    customer_uk = next(c for c in uniques["customers"] if c["name"] == "uk_customers_identity")
    assert customer_uk["column_names"] == ["id_type", "id_number_hash"]
    assert any(c["name"] == "uk_policies_policy_number" for c in uniques["policies"])
    assert any(c["name"] == "uk_archives_object_key" for c in uniques["contract_archives"])
    assert {c["name"] for c in uniques["insurance_products"]} >= {
        "uk_products_code",
        "uk_products_name",
    }

    indexes = meta["indexes"]
    assert isinstance(indexes, dict)
    index_names = {t: {i["name"] for i in idx_list} for t, idx_list in indexes.items()}
    assert "idx_users_status" in index_names["users"]
    assert "idx_customers_name" in index_names["customers"]
    assert {
        "idx_policies_product_id",
        "idx_policies_policyholder_id",
        "idx_policies_insured_id",
        "idx_policies_created_by",
    } <= index_names["policies"]
    assert {
        "idx_archives_policy_id",
        "idx_archives_status",
        "idx_archives_registered_by",
        "idx_archives_registered_at",
        "idx_archives_archived_at",
        "idx_archives_sha256",
        "idx_archives_category",
        "idx_archives_status_registered_at",
    } <= index_names["contract_archives"]
    assert {
        "idx_audit_created_at",
        "idx_audit_user_id",
        "idx_audit_action",
        "idx_audit_resource",
    } <= index_names["audit_logs"]

    pk = meta["pk"]
    assert pk == {
        "user_roles": ["user_id", "role_id"],
        "role_permissions": ["role_id", "permission_id"],
    }


async def test_policy_expiry_check_constraint(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'policies' "
                "AND CONSTRAINT_TYPE = 'CHECK'"
            )
        )
        names = {row[0] for row in rows}

    assert "ck_policies_expiry_after_effective" in names


async def test_expected_columns_present(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as conn:

        def _columns(sync_conn) -> dict[str, set[str]]:
            inspector = inspect(sync_conn)
            return {
                table: {c["name"] for c in inspector.get_columns(table)}
                for table in ("customers", "contract_archives", "archive_status_logs", "audit_logs")
            }

        columns = await conn.run_sync(_columns)

    assert {
        "id_number_encrypted",
        "id_number_hash",
        "id_number_masked",
    } <= columns["customers"]
    assert {
        "original_filename",
        "file_ext",
        "mime_type",
        "file_size",
        "sha256",
        "object_key",
        "preview_object_key",
        "status",
        "registered_by",
        "registered_at",
        "archived_at",
        "remark",
    } <= columns["contract_archives"]
    assert {"from_status", "to_status", "action", "reason", "operator_id"} <= columns[
        "archive_status_logs"
    ]
    assert {"detail", "ip_address", "request_id", "result"} <= columns["audit_logs"]
    # archive_status_logs / audit_logs 只有 created_at，没有 updated_at
    assert "updated_at" not in columns["archive_status_logs"]
    assert "updated_at" not in columns["audit_logs"]


async def test_models_match_database_schema(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as conn:

        def _diff(sync_conn) -> list[object]:
            context = MigrationContext.configure(sync_conn)
            return list(compare_metadata(context, Base.metadata))

        diffs = await conn.run_sync(_diff)

    assert diffs == []


async def test_downgrade_base_then_upgrade_head(db_engine: AsyncEngine) -> None:
    cfg = alembic_config()

    # Alembic 的 env.py 内部会 asyncio.run()，放到线程里执行以免与测试事件循环冲突
    await asyncio.to_thread(command.downgrade, cfg, "base")
    assert EXPECTED_TABLES.isdisjoint(await _table_names(db_engine))

    await asyncio.to_thread(command.upgrade, cfg, "head")
    assert EXPECTED_TABLES <= await _table_names(db_engine)
