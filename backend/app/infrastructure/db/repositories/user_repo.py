"""用户仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import Page, User
from app.domain.enums import RoleCode, UserStatus
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import Role, UserRole
from app.infrastructure.db.models import User as UserModel

LIKE_ESCAPE = "\\"


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like_pattern(value: str) -> str:
    return f"%{_escape_like(value)}%"


def _to_entity(row: UserModel) -> User:
    return User(
        id=row.id,
        username=row.username,
        password_hash=row.password_hash,
        real_name=row.real_name,
        phone=row.phone,
        status=UserStatus(row.status),
        must_change_password=row.must_change_password,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: int) -> User | None:
        row = await self._session.get(UserModel, user_id)
        return _to_entity(row) if row is not None else None

    async def get_by_username(self, username: str) -> User | None:
        row = (
            await self._session.execute(select(UserModel).where(UserModel.username == username))
        ).scalar_one_or_none()
        return _to_entity(row) if row is not None else None

    async def get_by_username_exists(self, username: str) -> bool:
        count = await self._session.scalar(
            select(func.count()).select_from(UserModel).where(UserModel.username == username)
        )
        return bool(count)

    async def list_paged(
        self,
        *,
        page: int,
        page_size: int,
        status: UserStatus | None = None,
        keyword: str | None = None,
    ) -> Page[User]:
        conditions = []
        if status is not None:
            conditions.append(UserModel.status == status.value)
        if keyword:
            pattern = _like_pattern(keyword)
            conditions.append(
                or_(
                    UserModel.username.like(pattern, escape=LIKE_ESCAPE),
                    UserModel.real_name.like(pattern, escape=LIKE_ESCAPE),
                )
            )

        total = int(
            await self._session.scalar(
                select(func.count()).select_from(UserModel).where(*conditions)
            )
            or 0
        )
        rows = (
            await self._session.scalars(
                select(UserModel)
                .where(*conditions)
                .order_by(UserModel.id.asc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        ).all()
        return Page(
            items=tuple(_to_entity(row) for row in rows),
            total=total,
            page=page,
            page_size=page_size,
        )

    async def create(
        self,
        *,
        username: str,
        password_hash: str,
        real_name: str,
        phone: str | None,
        status: UserStatus = UserStatus.PENDING,
        must_change_password: bool = False,
    ) -> User:
        now = utcnow()
        row = UserModel(
            username=username,
            password_hash=password_hash,
            real_name=real_name,
            phone=phone,
            status=status.value,
            must_change_password=must_change_password,
            created_at=now,
            updated_at=now,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_entity(row)

    async def update(self, user: User) -> User:
        row = await self._session.get(UserModel, user.id)
        if row is None:
            raise DomainError(ErrorCode.NOT_FOUND, "用户不存在")
        row.real_name = user.real_name
        row.phone = user.phone
        row.status = user.status.value
        row.password_hash = user.password_hash
        row.must_change_password = user.must_change_password
        row.updated_at = utcnow()
        await self._session.flush()
        return _to_entity(row)

    async def set_roles(self, user_id: int, role_ids: Sequence[int]) -> None:
        unique_ids = list(dict.fromkeys(int(role_id) for role_id in role_ids))
        await self._session.execute(delete(UserRole).where(UserRole.user_id == user_id))
        if unique_ids:
            self._session.add_all(
                [UserRole(user_id=user_id, role_id=role_id) for role_id in unique_ids]
            )
        await self._session.flush()

    async def count_active_admins(self) -> int:
        total = await self._session.scalar(
            select(func.count(func.distinct(UserModel.id)))
            .select_from(UserModel)
            .join(UserRole, UserRole.user_id == UserModel.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserModel.status == UserStatus.ACTIVE.value,
                Role.code == RoleCode.ADMIN.value,
            )
        )
        return int(total or 0)
