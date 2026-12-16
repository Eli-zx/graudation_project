"""演示档案文件生成：输出真实可打开的小文件（PDF / OFD / JPG / JPEG / PNG）。

约定：
- 生成结果只用于演示数据；内容写入合成保单号、合同名称、档案编号与登记日期，不含真实个人敏感信息；
- PDF 使用 reportlab 内置中文字体 STSong-Light；图片优先使用系统中文 TrueType 字体，
  无中文字体时降级为英文占位文本，保证跨平台可运行；
- OFD 复用 `app/demo_data/sample.ofd`（可被 easyofd 正常解析转换）。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from threading import Lock

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

_DATA_DIR = Path(__file__).resolve().parents[2] / "demo_data"
_PDF_FONT_NAME = "STSong-Light"
_LOCAL_OFFSET = timedelta(hours=8)
_FONT_LOCK = Lock()
_PDF_FONT_READY = False

_CATEGORY_LABELS: dict[str, str] = {
    "main_contract": "主合同",
    "endorsement": "批单",
    "attachment": "附件",
    "image": "影像件",
}
_IMAGE_FONT_CANDIDATES: tuple[str, ...] = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)
_IMAGE_FORMATS: dict[str, str] = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG"}


@dataclass(frozen=True, slots=True)
class FileRenderContext:
    """单个档案文件的内容上下文（全部为合成演示信息）。"""

    archive_ref: str
    policy_number: str
    contract_name: str
    category: str
    registered_at: datetime  # UTC naive，与数据库约定一致


def _ensure_pdf_font() -> None:
    global _PDF_FONT_READY
    if _PDF_FONT_READY:
        return
    with _FONT_LOCK:
        if not _PDF_FONT_READY:
            pdfmetrics.registerFont(UnicodeCIDFont(_PDF_FONT_NAME))
            _PDF_FONT_READY = True


@lru_cache(maxsize=8)
def _load_image_font(size: int) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, bool]:
    for candidate in _IMAGE_FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size), True
            except OSError:
                continue
    try:
        default_font = ImageFont.load_default(size=size)
    except TypeError:  # 旧版 Pillow 的 load_default 不支持 size 参数
        default_font = ImageFont.load_default()
    return default_font, False


def _local_date_text(registered_at: datetime) -> str:
    return (registered_at + _LOCAL_OFFSET).strftime("%Y-%m-%d")


def render_pdf(context: FileRenderContext) -> bytes:
    """生成单页 A4 演示合同 PDF。"""
    _ensure_pdf_font()
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    category_label = _CATEGORY_LABELS.get(context.category, context.category)

    pdf.setStrokeColor(colors.HexColor("#8a9bb5"))
    pdf.setLineWidth(1)
    pdf.rect(18 * mm, 18 * mm, width - 36 * mm, height - 36 * mm)

    pdf.setFillColor(colors.HexColor("#24466b"))
    pdf.setFont(_PDF_FONT_NAME, 18)
    pdf.drawCentredString(width / 2, height - 36 * mm, context.contract_name)

    pdf.setFillColor(colors.HexColor("#333333"))
    pdf.setFont(_PDF_FONT_NAME, 11)
    rows = (
        ("保单编号", context.policy_number),
        ("档案编号", context.archive_ref),
        ("文件类别", category_label),
        ("登记日期", _local_date_text(context.registered_at)),
    )
    y = height - 58 * mm
    for label, value in rows:
        pdf.drawString(28 * mm, y, f"{label}：{value}")
        y -= 9 * mm

    pdf.setFont(_PDF_FONT_NAME, 10)
    pdf.setFillColor(colors.HexColor("#555555"))
    body_lines = (
        "兹证明本文件为保险合同电子归档系统中的合同档案电子件。",
        "本页内容由系统演示数据生成，仅用于功能演示与测试。",
        "文件登记时已校验格式并计算 SHA-256 摘要，归档状态以系统记录为准。",
    )
    y -= 6 * mm
    for line in body_lines:
        pdf.drawString(28 * mm, y, line)
        y -= 7 * mm

    pdf.setStrokeColor(colors.HexColor("#b0b8c4"))
    pdf.line(28 * mm, 34 * mm, width - 28 * mm, 34 * mm)
    pdf.setFont(_PDF_FONT_NAME, 9)
    pdf.setFillColor(colors.HexColor("#777777"))
    pdf.drawString(28 * mm, 28 * mm, f"保险合同电子归档系统 · 档案编号 {context.archive_ref}")
    pdf.drawRightString(width - 28 * mm, 28 * mm, "第 1 页 / 共 1 页")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def render_image(file_ext: str, context: FileRenderContext) -> bytes:
    """生成 640×480 的文档影像（JPG/JPEG/PNG）。"""
    image_format = _IMAGE_FORMATS.get(file_ext)
    if image_format is None:
        raise ValueError(f"不支持的图片格式：{file_ext}")

    width, height = 640, 480
    image = Image.new("RGB", (width, height), "#f5f3ee")
    draw = ImageDraw.Draw(image)
    title_font, has_cjk = _load_image_font(24)
    label_font, _ = _load_image_font(16)
    small_font, _ = _load_image_font(13)

    draw.rectangle((18, 18, width - 18, height - 18), outline="#9a8f7a", width=2)
    draw.rectangle((18, 18, width - 18, 76), fill="#2f5d9e")
    category_label = _CATEGORY_LABELS.get(context.category, context.category)
    if has_cjk:
        title = f"{context.contract_name}（{category_label}影像件）"
    else:
        title = f"CONTRACT ARCHIVE IMAGE [{context.category}]"
    draw.text((34, 30), title[:26], fill="#ffffff", font=title_font)

    rows = (
        ("保单编号" if has_cjk else "Policy No.", context.policy_number),
        ("档案编号" if has_cjk else "Archive No.", context.archive_ref),
        ("登记日期" if has_cjk else "Registered", _local_date_text(context.registered_at)),
        ("文件格式" if has_cjk else "Format", file_ext.upper()),
    )
    y = 104
    for label, value in rows:
        draw.text((40, y), f"{label}:", fill="#4a4a4a", font=label_font)
        draw.text((150, y), value, fill="#1f2d3d", font=label_font)
        y += 38

    draw.line((40, 270, width - 40, 270), fill="#c8c0b0", width=1)
    for index in range(5):
        line_y = 292 + index * 24
        draw.line((40, line_y, width - 120 - index * 20, line_y), fill="#d8d2c6", width=2)

    draw.ellipse((width - 170, height - 170, width - 50, height - 50), outline="#c0392b", width=3)
    stamp_text = "电子档案" if has_cjk else "ARCHIVED"
    draw.text((width - 148, height - 122), stamp_text, fill="#c0392b", font=small_font)
    draw.text(
        (40, height - 52),
        "保险合同电子归档系统 · 演示影像件",
        fill="#7a7264",
        font=small_font,
    )

    buffer = io.BytesIO()
    if image_format == "JPEG":
        image.save(buffer, format="JPEG", quality=82, optimize=False)
    else:
        image.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


@lru_cache(maxsize=1)
def load_sample_ofd() -> bytes:
    """读取随仓库提交的可转换 OFD 样例字节。"""
    path = _DATA_DIR / "sample.ofd"
    return path.read_bytes()


def generate_file_bytes(file_ext: str, context: FileRenderContext) -> bytes:
    """按扩展名生成对应格式的真实文件字节。"""
    ext = file_ext.lower()
    if ext == "pdf":
        return render_pdf(context)
    if ext == "ofd":
        return load_sample_ofd()
    if ext in _IMAGE_FORMATS:
        return render_image(ext, context)
    raise ValueError(f"不支持的文件格式：{file_ext}")
