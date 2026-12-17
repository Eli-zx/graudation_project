"""保单台账查询应用服务：参数归一化与分页委托。"""

from __future__ import annotations

from app.domain.entities import Page, PolicyListRow
from app.domain.repositories import PolicyQueryRepository


async def list_policies(
    *,
    policy_number: str | None,
    product_id: int | None,
    created_by: int | None,
    page: int,
    page_size: int,
    policy_repo: PolicyQueryRepository,
) -> Page[PolicyListRow]:
    keyword = policy_number.strip() if isinstance(policy_number, str) else None
    if keyword == "":
        keyword = None
    return await policy_repo.list_paged(
        policy_number=keyword,
        product_id=product_id,
        created_by=created_by,
        page=page,
        page_size=page_size,
    )
