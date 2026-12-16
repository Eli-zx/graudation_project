"""对象存储端口（领域层定义；基础设施层用 MinIO 实现，测试用 FakeStorage 实现）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol


class Storage(Protocol):
    """合同文件对象存储接口。

    - upload_file：把本地临时文件上传为对象；
    - download_to_file：把对象下载到本地临时文件；
    - iter_chunks：按块异步迭代对象内容（供预览/下载流式响应）；
    - remove_object / object_exists：删除与存在性检查；
    - 实现类失败时抛 InfrastructureError，内部细节不暴露给终端用户。
    """

    async def upload_file(
        self, object_key: str, file_path: Path, content_type: str
    ) -> None: ...

    async def download_to_file(self, object_key: str, dest_path: Path) -> None: ...

    def iter_chunks(
        self, object_key: str, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]: ...

    async def remove_object(self, object_key: str) -> None: ...

    async def object_exists(self, object_key: str) -> bool: ...
