"""Excel 导出构建器单元测试：列头、字段映射、脱敏值、UTC+8 时间、公式注入防护。"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.domain.entities import ArchiveExportRow, ContractArchive
from app.domain.enums import ArchiveStatus, FileCategory
from app.infrastructure.export.excel import (
    CATEGORY_LABELS,
    COLUMNS,
    STATUS_LABELS,
    WORKSHEET_NAME,
    build_archives_workbook,
    format_utc8,
    sanitize_cell,
)


def _archive(
    *,
    contract_name: str = "主合同",
    category: FileCategory = FileCategory.MAIN_CONTRACT,
    original_filename: str = "contract.pdf",
    file_ext: str = "pdf",
    file_size: int = 2048,
    status: ArchiveStatus = ArchiveStatus.ARCHIVED,
    registered_at: datetime = datetime(2026, 1, 15, 10, 0, 0),
    archived_at: datetime | None = datetime(2026, 1, 20, 9, 0, 0),
    remark: str | None = "备注",
) -> ContractArchive:
    return ContractArchive(
        id=1,
        policy_id=10,
        contract_name=contract_name,
        category=category,
        original_filename=original_filename,
        file_ext=file_ext,
        mime_type="application/pdf",
        file_size=file_size,
        sha256="a" * 64,
        object_key="contracts/2026/01/x",
        preview_object_key=None,
        status=status,
        registered_by=1,
        registered_at=registered_at,
        archived_at=archived_at,
        remark=remark,
        created_at=registered_at,
        updated_at=registered_at,
    )


def _row(
    *,
    archive: ContractArchive | None = None,
    registered_by_name: str | None = "操作员",
) -> ArchiveExportRow:
    return ArchiveExportRow(
        archive=archive or _archive(),
        policy_number="P-0001",
        product_name="定期寿险",
        policyholder_name="张三",
        policyholder_id_number_masked="360***********1234",
        insured_name="李四",
        insured_id_number_masked="911***********4567",
        registered_by_name=registered_by_name,
    )


def _load_rows(rows: list[ArchiveExportRow]) -> list[tuple[object, ...]]:
    buffer = build_archives_workbook(rows)
    assert isinstance(buffer, BytesIO)
    assert buffer.tell() == 0
    workbook = load_workbook(buffer)
    sheet = workbook[WORKSHEET_NAME]
    return list(sheet.iter_rows(values_only=True))


def test_header_columns_and_sheet_name() -> None:
    buffer = build_archives_workbook([])
    workbook = load_workbook(buffer)

    assert workbook.sheetnames == [WORKSHEET_NAME]
    sheet = workbook[WORKSHEET_NAME]
    header = [cell.value for cell in sheet[1]]
    assert header == list(COLUMNS)
    assert header == [
        "序号",
        "保单编号",
        "合同名称",
        "文件类别",
        "险种",
        "投保人姓名",
        "投保人证件号（脱敏）",
        "被保险人姓名",
        "被保险人证件号（脱敏）",
        "文件名",
        "格式",
        "大小(KB)",
        "归档状态",
        "登记人",
        "登记时间",
        "归档时间",
        "备注",
    ]


def test_row_values_mapping_and_utc8_times() -> None:
    rows = _load_rows([_row()])

    assert len(rows) == 2
    assert rows[1] == (
        1,
        "P-0001",
        "主合同",
        "主合同",
        "定期寿险",
        "张三",
        "360***********1234",
        "李四",
        "911***********4567",
        "contract.pdf",
        "pdf",
        2.0,
        "已归档",
        "操作员",
        "2026-01-15 18:00:00",
        "2026-01-20 17:00:00",
        "备注",
    )


def test_optional_fields_become_empty_strings_and_sequence_increments() -> None:
    first = _row(
        archive=_archive(
            archived_at=None, remark=None, file_size=1500, status=ArchiveStatus.PENDING_ARCHIVE
        ),
        registered_by_name=None,
    )
    second = _row(archive=_archive(contract_name="批单"))

    rows = _load_rows([first, second])

    assert len(rows) == 3
    assert rows[1][0] == 1
    assert rows[1][11] == round(1500 / 1024, 2)
    assert rows[1][12] == "待归档"
    assert rows[1][13] in ("", None)
    assert rows[1][15] in ("", None)
    assert rows[1][16] in ("", None)
    assert rows[2][0] == 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("=SUM(A1:A2)", "'=SUM(A1:A2)"),
        ("+1+2", "'+1+2"),
        ("-cmd|' /C calc'!A0", "'-cmd|' /C calc'!A0"),
        ("@SUM(1,2)", "'@SUM(1,2)"),
        ("\t=1", "'\t=1"),
        ("\r=1", "'\r=1"),
        ("普通文本", "普通文本"),
        ("中间=等号", "中间=等号"),
        ("", ""),
    ],
)
def test_sanitize_cell_formula_injection(raw: str, expected: str) -> None:
    assert sanitize_cell(raw) == expected


def test_sanitize_cell_leaves_non_strings_unchanged() -> None:
    assert sanitize_cell(None) is None
    assert sanitize_cell(12) == 12
    assert sanitize_cell(1.5) == 1.5


def test_workbook_sanitizes_formula_like_text_cells() -> None:
    row = ArchiveExportRow(
        archive=_archive(
            contract_name="=HYPERLINK(\"http://evil\")",
            original_filename="-malicious.pdf",
            remark="+1+1",
        ),
        policy_number="=1+1",
        product_name="@product",
        policyholder_name="-张三",
        policyholder_id_number_masked="360***********1234",
        insured_name="李四",
        insured_id_number_masked="911***********4567",
        registered_by_name="=cmd",
    )

    rows = _load_rows([row])

    values = rows[1]
    assert values[1] == "'=1+1"
    assert values[2] == "'=HYPERLINK(\"http://evil\")"
    assert values[4] == "'@product"
    assert values[5] == "'-张三"
    assert values[9] == "'-malicious.pdf"
    assert values[13] == "'=cmd"
    assert values[16] == "'+1+1"
    assert values[0] == 1  # 数字不受影响
    assert values[11] == 2.0


def test_label_maps_cover_all_categories_and_statuses() -> None:
    assert CATEGORY_LABELS == {
        FileCategory.MAIN_CONTRACT: "主合同",
        FileCategory.ENDORSEMENT: "批单",
        FileCategory.ATTACHMENT: "附件",
        FileCategory.IMAGE: "影像件",
    }
    assert STATUS_LABELS == {
        ArchiveStatus.PENDING_ARCHIVE: "待归档",
        ArchiveStatus.PENDING_CORRECTION: "待补正",
        ArchiveStatus.ARCHIVED: "已归档",
        ArchiveStatus.VOIDED: "已作废",
    }


def test_format_utc8_handles_none_and_day_rollover() -> None:
    assert format_utc8(None) == ""
    assert format_utc8(datetime(2026, 3, 1, 20, 30, 0)) == "2026-03-02 04:30:00"
