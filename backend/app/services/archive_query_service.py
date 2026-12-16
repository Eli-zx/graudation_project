"""归档检索应用服务：证件号摘要匹配与查询委托。"""

from __future__ import annotations

from app.core.security import IdNumberHasher
from app.domain.entities import ArchiveSearchRow, Page
from app.domain.filters import ArchiveFilter
from app.domain.repositories import ArchiveRepository


def build_id_number_hashes(
    id_number: str | None, hasher: IdNumberHasher
) -> tuple[str, ...]:
    """生成证件号摘要候选：兼容规范化大写（身份证/护照/信用代码）与保留原大小写两种存储。

    过滤层已去除空白字符；分别对原样与大写计算 HMAC-SHA256 并去重。
    """
    if not id_number:
        return ()
    compact = "".join(id_number.split())
    if not compact:
        return ()
    candidates = [compact, compact.upper()]
    return tuple(dict.fromkeys(hasher.hash(candidate) for candidate in candidates))


async def search_archives(
    *,
    archive_filter: ArchiveFilter,
    page: int,
    page_size: int,
    archive_repo: ArchiveRepository,
    hasher: IdNumberHasher,
) -> Page[ArchiveSearchRow]:
    hashes = build_id_number_hashes(archive_filter.id_number, hasher)
    return await archive_repo.search(
        archive_filter=archive_filter,
        id_number_hashes=hashes,
        page=page,
        page_size=page_size,
    )


async def list_registrars(*, archive_repo: ArchiveRepository) -> list[tuple[int, str]]:
    return await archive_repo.list_registrars()
