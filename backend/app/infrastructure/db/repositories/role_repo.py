"""角色与权限点仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import Permission, Role
from app.domain.enums import RoleCode
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import RolePermission, UserRole


def _to_role(row: RoleModel, permission_ids: tuple[int, ...] = ()) -> Role:
    return Role(
        id=row.id,
        code=row.code,
        name=row.name,
        description=row.description,
        is_builtin=row.is_builtin,
        permission_ids=permission_ids,
    )


def _to_permission(row: PermissionModel) -> Permission:
    return Permission(
        id=row.id,
        code=row.code,
        name=row.name,
        module=row.module,
        type=row.type,
        sort_order=row.sort_order,
    )


class SqlAlchemyRoleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _permission_map(self, role_ids: Sequence[int]) -> dict[int, tuple[int, ...]]:
        if not role_ids:
            return {}
        rows = (
            await self._session.execute(
                select(RolePermission.role_id, RolePermission.permission_id)
                .where(RolePermission.role_id.in_(role_ids))
                .order_by(RolePermission.permission_id)
            )
        ).all()
        grouped: dict[int, list[int]] = {}
        for role_id, permission_id in rows:
            grouped.setdefault(role_id, []).append(permission_id)
        return {role_id: tuple(pids) for role_id, pids in grouped.items()}

    async def get_by_id(self, role_id: int) -> Role | None:
        row = await self._session.get(RoleModel, role_id)
        if row is None:
            return None
        pmap = await self._permission_map([row.id])
        return _to_role(row, pmap.get(row.id, ()))

    async def get_by_code(self, code: str) -> Role | None:
        row = (
            await self._session.execute(select(RoleModel).where(RoleModel.code == code))
        ).scalar_one_or_none()
        if row is None:
            return None
        pmap = await self._permission_map([row.id])
        return _to_role(row, pmap.get(row.id, ()))

    async def get_by_ids(self, role_ids: Sequence[int]) -> list[Role]:
        unique_ids = list(dict.fromkeys(int(role_id) for role_id in role_ids))
        if not unique_ids:
            return []
        rows = (
            await self._session.scalars(
                select(RoleModel).where(RoleModel.id.in_(unique_ids)).order_by(RoleModel.id)
            )
        ).all()
        pmap = await self._permission_map([row.id for row in rows])
        return [_to_role(row, pmap.get(row.id, ())) for row in rows]

    async def list_roles_with_permissions(self) -> list[Role]:
        rows = (await self._session.scalars(select(RoleModel).order_by(RoleModel.id))).all()
        pmap = await self._permission_map([row.id for row in rows])
        return [_to_role(row, pmap.get(row.id, ())) for row in rows]

    async def get_roles_for_user(self, user_id: int) -> list[Role]:
        rows = (
            await self._session.scalars(
                select(RoleModel)
                .join(UserRole, UserRole.role_id == RoleModel.id)
                .where(UserRole.user_id == user_id)
                .order_by(RoleModel.id)
            )
        ).all()
        pmap = await self._permission_map([row.id for row in rows])
        return [_to_role(row, pmap.get(row.id, ())) for row in rows]

    async def replace_role_permissions(
        self, role_id: int, permission_ids: Sequence[int]
    ) -> None:
        unique_ids = list(dict.fromkeys(int(pid) for pid in permission_ids))
        await self._session.execute(
            delete(RolePermission).where(RolePermission.role_id == role_id)
        )
        if unique_ids:
            self._session.add_all(
                [
                    RolePermission(role_id=role_id, permission_id=permission_id)
                    for permission_id in unique_ids
                ]
            )
        await self._session.flush()


class SqlAlchemyPermissionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self) -> list[Permission]:
        rows = (
            await self._session.scalars(
                select(PermissionModel).order_by(
                    PermissionModel.module, PermissionModel.sort_order, PermissionModel.id
                )
            )
        ).all()
        return [_to_permission(row) for row in rows]

    async def list_by_ids(self, permission_ids: Sequence[int]) -> list[Permission]:
        unique_ids = list(dict.fromkeys(int(pid) for pid in permission_ids))
        if not unique_ids:
            return []
        rows = (
            await self._session.scalars(
                select(PermissionModel)
                .where(PermissionModel.id.in_(unique_ids))
                .order_by(PermissionModel.id)
            )
        ).all()
        return [_to_permission(row) for row in rows]

    async def get_permission_codes_for_user(self, user_id: int) -> frozenset[str]:
        # 拥有 admin 角色的用户恒得全部权限点（admin 角色权限固定不可改）
        admin_role_count = await self._session.scalar(
            select(func.count())
            .select_from(UserRole)
            .join(RoleModel, RoleModel.id == UserRole.role_id)
            .where(
                UserRole.user_id == user_id,
                RoleModel.code == RoleCode.ADMIN.value,
            )
        )
        if admin_role_count:
            codes = (await self._session.scalars(select(PermissionModel.code))).all()
        else:
            codes = (
                await self._session.scalars(
                    select(PermissionModel.code)
                    .distinct()
                    .join(
                        RolePermission,
                        RolePermission.permission_id == PermissionModel.id,
                    )
                    .join(UserRole, UserRole.role_id == RolePermission.role_id)
                    .where(UserRole.user_id == user_id)
                )
            ).all()
        return frozenset(codes)
