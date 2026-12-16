"""OFD 转 PDF 端口（领域层定义；基础设施层用 easyofd 实现，测试可注入 Fake）。"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.domain.errors import ErrorCode

OFD_PREVIEW_FAILED = ErrorCode.OFD_PREVIEW_FAILED


class OfdConverterError(Exception):
    """OFD 转 PDF 适配层失败；服务层统一映射为 OFD_PREVIEW_FAILED（不向前端暴露细节）。"""


class OfdConverter(Protocol):
    async def to_pdf(self, src_path: Path) -> bytes:
        """把本地 OFD 文件转换为 PDF 字节；失败抛 OfdConverterError。"""
        ...
