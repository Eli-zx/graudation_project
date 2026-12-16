"""归档状态机（纯函数，无框架依赖）。

合法流转（Spec 4.2.10 / 7.6）：
- archive:            pending_archive -> archived
- return_correction:  pending_archive -> pending_correction（必填原因）
- resubmit:           pending_correction -> pending_archive
- return_to_pending:  archived -> pending_archive（必填原因）
- void:               pending_archive / pending_correction / archived -> voided（必填原因）
- voided 为终态，不可再流转；register 只用于登记初始记录，不可作为流转动作。
"""

from __future__ import annotations

from app.domain.enums import ArchiveStatus, StatusAction
from app.domain.errors import DomainError, ErrorCode

TRANSITIONS: dict[StatusAction, frozenset[ArchiveStatus]] = {
    StatusAction.ARCHIVE: frozenset({ArchiveStatus.PENDING_ARCHIVE}),
    StatusAction.RETURN_CORRECTION: frozenset({ArchiveStatus.PENDING_ARCHIVE}),
    StatusAction.RESUBMIT: frozenset({ArchiveStatus.PENDING_CORRECTION}),
    StatusAction.RETURN_TO_PENDING: frozenset({ArchiveStatus.ARCHIVED}),
    StatusAction.VOID: frozenset(
        {
            ArchiveStatus.PENDING_ARCHIVE,
            ArchiveStatus.PENDING_CORRECTION,
            ArchiveStatus.ARCHIVED,
        }
    ),
}

TARGET_STATUS: dict[StatusAction, ArchiveStatus] = {
    StatusAction.ARCHIVE: ArchiveStatus.ARCHIVED,
    StatusAction.RETURN_CORRECTION: ArchiveStatus.PENDING_CORRECTION,
    StatusAction.RESUBMIT: ArchiveStatus.PENDING_ARCHIVE,
    StatusAction.RETURN_TO_PENDING: ArchiveStatus.PENDING_ARCHIVE,
    StatusAction.VOID: ArchiveStatus.VOIDED,
}

REASON_REQUIRED: frozenset[StatusAction] = frozenset(
    {
        StatusAction.RETURN_CORRECTION,
        StatusAction.RETURN_TO_PENDING,
        StatusAction.VOID,
    }
)


def transition(current: ArchiveStatus, action: StatusAction) -> ArchiveStatus:
    """计算目标状态；非法流转抛 DomainError(ARCHIVE_INVALID_TRANSITION)。"""
    allowed = TRANSITIONS.get(action)
    if allowed is None or current not in allowed:
        raise DomainError(
            ErrorCode.ARCHIVE_INVALID_TRANSITION,
            f"状态 {current.value} 不允许执行操作 {action.value}",
        )
    return TARGET_STATUS[action]


def requires_reason(action: StatusAction) -> bool:
    """该动作是否必须填写原因（退回补正/退回待归档/作废）。"""
    return action in REASON_REQUIRED
