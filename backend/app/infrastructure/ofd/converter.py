"""EasyOfdConverter：基于 easyofd 的 OFD -> PDF 转换适配器。

- 真实转换（easyofd，内部依赖 PyMuPDF 等阻塞库）经 anyio.to_thread.run_sync 进线程池；
- 每进程对同一事件循环最多 2 个并发转换（asyncio.Semaphore(2)，按运行中的事件循环懒创建，
  避免跨事件循环复用 asyncio 原语的问题）；
- 转换结果必须是非空且以 `%PDF-` 开头的字节，否则抛 OfdConverterError。
"""

from __future__ import annotations

import asyncio
import weakref
from pathlib import Path

import anyio

from app.domain.ofd import OfdConverterError

_MAX_CONCURRENT_CONVERSIONS = 2

# 每个事件循环一个 Semaphore(2)：生产单 worker 单循环即全局并发上限 2
_SEMAPHORES: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _get_conversion_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    semaphore = _SEMAPHORES.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(_MAX_CONCURRENT_CONVERSIONS)
        _SEMAPHORES[loop] = semaphore
    return semaphore


class EasyOfdConverter:
    def to_pdf_sync(self, src_path: Path) -> bytes:
        """阻塞实现：在调用线程同步执行 easyofd 转换（由 to_pdf 放进线程池调用）。"""
        # 延迟导入：避免应用启动就加载 PyMuPDF/easyofd 等重依赖与告警输出
        from easyofd import OFD

        try:
            reader = OFD()
            reader.read(str(src_path), fmt="path")
            result = reader.to_pdf()
        except Exception as exc:
            raise OfdConverterError("OFD 转换失败") from exc

        if not isinstance(result, (bytes, bytearray)) or not result:
            raise OfdConverterError("OFD 转换结果为空")
        data = bytes(result)
        if not data.startswith(b"%PDF-"):
            raise OfdConverterError("OFD 转换结果不是 PDF")
        return data

    async def to_pdf(self, src_path: Path) -> bytes:
        semaphore = _get_conversion_semaphore()
        async with semaphore:
            return await anyio.to_thread.run_sync(self.to_pdf_sync, src_path)
