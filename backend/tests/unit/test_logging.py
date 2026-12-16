"""loguru 日志配置测试：双输出、request_id 注入、脱敏、异常栈。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from loguru import logger

from app.core.config import Settings
from app.core.logging import (
    DEFAULT_REQUEST_ID,
    get_request_id,
    redact_mapping,
    reset_request_id,
    set_request_id,
    setup_logging,
)


@pytest.fixture(autouse=True)
def _clean_logger() -> Iterator[None]:
    logger.remove()
    yield
    logger.remove()


def _settings_with_log_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "nested" / "app.log"))
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    return Settings(_env_file=None)  # type: ignore[call-arg]


def _lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_setup_logging_writes_console_and_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings_with_log_file(monkeypatch, tmp_path)
    setup_logging(settings)

    logger.info("hello 日志")

    log_file = Path(settings.log_file)
    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "hello 日志" in content
    assert "| INFO" in content
    assert f" | {DEFAULT_REQUEST_ID} | " in content

    captured = capsys.readouterr()
    assert "hello 日志" in captured.err


def test_request_id_injected_from_context(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = _settings_with_log_file(monkeypatch, tmp_path)
    setup_logging(settings)

    token = set_request_id("req-abc")
    try:
        logger.info("with rid")
    finally:
        reset_request_id(token)
    logger.info("without rid")

    lines = _lines(Path(settings.log_file))
    with_line = next(line for line in lines if "with rid" in line)
    without_line = next(line for line in lines if "without rid" in line)
    assert " | req-abc | " in with_line
    assert f" | {DEFAULT_REQUEST_ID} | " in without_line
    assert get_request_id() is None


def test_bound_request_id_not_overwritten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = _settings_with_log_file(monkeypatch, tmp_path)
    setup_logging(settings)

    captured: list[str] = []
    logger.add(
        lambda message: captured.append(str(message)),
        format="{extra}",
        level="DEBUG",
    )
    logger.bind(request_id="bound-1", password="p@ss", id_number="360102199001011234").info(
        "sensitive extra"
    )

    assert len(captured) == 1
    extra_repr = captured[0]
    assert "'request_id': 'bound-1'" in extra_repr
    assert "p@ss" not in extra_repr
    assert "360102199001011234" not in extra_repr
    assert "'password': '***'" in extra_repr
    assert "'id_number': '***'" in extra_repr


def test_redact_mapping_recursively() -> None:
    data = {
        "password": "x",
        "token": "t",
        "nested": {"id_number": "123", "secret_key": "s", "ok": 1},
        "items": [{"authorization": "Bearer abc"}, {"ok": 2}],
        "plain": "visible",
    }

    redacted = redact_mapping(data)

    assert redacted == {
        "password": "***",
        "token": "***",
        "nested": {"id_number": "***", "secret_key": "***", "ok": 1},
        "items": [{"authorization": "***"}, {"ok": 2}],
        "plain": "visible",
    }


def test_exception_stack_logged_to_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = _settings_with_log_file(monkeypatch, tmp_path)
    setup_logging(settings)

    try:
        raise ZeroDivisionError("division by zero")
    except ZeroDivisionError:
        logger.exception("boom 异常")

    content = Path(settings.log_file).read_text(encoding="utf-8")
    assert "boom 异常" in content
    assert "ZeroDivisionError" in content
    assert "Traceback" in content
