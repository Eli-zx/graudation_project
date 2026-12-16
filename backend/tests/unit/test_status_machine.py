"""状态机全组合测试：合法流转、非法流转与必填原因集合。"""

from __future__ import annotations

import pytest

from app.domain.enums import ArchiveStatus, StatusAction
from app.domain.errors import DomainError, ErrorCode
from app.domain.status_machine import (
    REASON_REQUIRED,
    TARGET_STATUS,
    TRANSITIONS,
    requires_reason,
    transition,
)

ALL_STATUSES = list(ArchiveStatus)
ALL_ACTIONS = list(StatusAction)

VALID_TRANSITIONS = [
    (ArchiveStatus.PENDING_ARCHIVE, StatusAction.ARCHIVE, ArchiveStatus.ARCHIVED),
    (
        ArchiveStatus.PENDING_ARCHIVE,
        StatusAction.RETURN_CORRECTION,
        ArchiveStatus.PENDING_CORRECTION,
    ),
    (
        ArchiveStatus.PENDING_CORRECTION,
        StatusAction.RESUBMIT,
        ArchiveStatus.PENDING_ARCHIVE,
    ),
    (ArchiveStatus.ARCHIVED, StatusAction.RETURN_TO_PENDING, ArchiveStatus.PENDING_ARCHIVE),
    (ArchiveStatus.PENDING_ARCHIVE, StatusAction.VOID, ArchiveStatus.VOIDED),
    (ArchiveStatus.PENDING_CORRECTION, StatusAction.VOID, ArchiveStatus.VOIDED),
    (ArchiveStatus.ARCHIVED, StatusAction.VOID, ArchiveStatus.VOIDED),
]


@pytest.mark.parametrize(("current", "action", "expected"), VALID_TRANSITIONS)
def test_valid_transitions(
    current: ArchiveStatus, action: StatusAction, expected: ArchiveStatus
) -> None:
    assert transition(current, action) is expected


@pytest.mark.parametrize(
    ("current", "action"),
    [
        (c, a)
        for c in ALL_STATUSES
        for a in ALL_ACTIONS
        if (c, a, TARGET_STATUS.get(a)) not in VALID_TRANSITIONS
        or a not in TRANSITIONS
    ],
)
def test_invalid_transitions_rejected(current: ArchiveStatus, action: StatusAction) -> None:
    with pytest.raises(DomainError) as exc_info:
        transition(current, action)

    assert exc_info.value.code == ErrorCode.ARCHIVE_INVALID_TRANSITION
    assert exc_info.value.http_status == 409


def test_voided_is_terminal() -> None:
    for action in ALL_ACTIONS:
        with pytest.raises(DomainError) as exc_info:
            transition(ArchiveStatus.VOIDED, action)
        assert exc_info.value.code == ErrorCode.ARCHIVE_INVALID_TRANSITION


def test_register_action_is_never_a_transition() -> None:
    assert StatusAction.REGISTER not in TRANSITIONS
    for current in ALL_STATUSES:
        with pytest.raises(DomainError) as exc_info:
            transition(current, StatusAction.REGISTER)
        assert exc_info.value.code == ErrorCode.ARCHIVE_INVALID_TRANSITION


def test_reason_required_actions_exact() -> None:
    assert REASON_REQUIRED == frozenset(
        {
            StatusAction.RETURN_CORRECTION,
            StatusAction.RETURN_TO_PENDING,
            StatusAction.VOID,
        }
    )
    for action in ALL_ACTIONS:
        expected = action in {
            StatusAction.RETURN_CORRECTION,
            StatusAction.RETURN_TO_PENDING,
            StatusAction.VOID,
        }
        assert requires_reason(action) is expected
