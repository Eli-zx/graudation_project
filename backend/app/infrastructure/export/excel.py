"""归档明细 Excel 导出构建器（openpyxl，同步实现，由应用层放入线程池调用）。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font

from app.domain.entities import ArchiveExportRow
from app.domain.enums import ArchiveStatus, FileCategory

WORKSHEET_NAME = "合同档案明细"

COLUMNS: tuple[str, ...] = (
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
)

CATEGORY_LABELS: dict[FileCategory, str] = {
    FileCategory.MAIN_CONTRACT: "主合同",
    FileCategory.ENDORSEMENT: "批单",
    FileCategory.ATTACHMENT: "附件",
    FileCategory.IMAGE: "影像件",
}

STATUS_LABELS: dict[ArchiveStatus, str] = {
    ArchiveStatus.PENDING_ARCHIVE: "待归档",
    ArchiveStatus.PENDING_CORRECTION: "待补正",
    ArchiveStatus.ARCHIVED: "已归档",
    ArchiveStatus.VOIDED: "已作废",
}

# Excel 公式注入：以这些字符开头的文本前置单引号按文本处理
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(value: object) -> object:
    if isinstance(value, str) and value and value[0] in _FORMULA_PREFIXES:
        return "'" + value
    return value


def format_utc8(value: datetime | None) -> str:
    """UTC naive datetime -> UTC+8 的 YYYY-MM-DD HH:MM:SS 展示字符串；None 为空串。"""
    if value is None:
        return ""
    return (value + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")


def _row_values(sequence: int, row: ArchiveExportRow) -> list[object]:
    archive = row.archive
    raw: list[object] = [
        sequence,
        row.policy_number,
        archive.contract_name,
        CATEGORY_LABELS[archive.category],
        row.product_name,
        row.policyholder_name,
        row.policyholder_id_number_masked,
        row.insured_name,
        row.insured_id_number_masked,
        archive.original_filename,
        archive.file_ext,
        round(archive.file_size / 1024, 2),
        STATUS_LABELS[archive.status],
        row.registered_by_name or "",
        format_utc8(archive.registered_at),
        format_utc8(archive.archived_at),
        archive.remark or "",
    ]
    return [sanitize_cell(value) for value in raw]


def build_archives_workbook(rows: Sequence[ArchiveExportRow]) -> BytesIO:
    """生成“合同档案明细”工作簿，返回定位到开头的 BytesIO。"""
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = WORKSHEET_NAME
    sheet.append(list(COLUMNS))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for sequence, row in enumerate(rows, start=1):
        sheet.append(_row_values(sequence, row))
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer
