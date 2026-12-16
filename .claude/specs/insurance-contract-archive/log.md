# Log: 保险合同电子归档系统

> 每条一句话记录执行过程中的坑、隐含规则与环境注意事项。

## T1 工程脚手架与中间件编排

- PyPI 下载环境：本机 `UV_DEFAULT_INDEX` 指向阿里云镜像且大包反复超时；`UV_DEFAULT_INDEX=https://pypi.org/simple UV_CONCURRENT_DOWNLOADS=2 UV_HTTP_TIMEOUT=120 uv sync` 成功（仅命令级覆盖，未改全局配置）。
- `uv` 托管 CPython 3.12.12 建于 `backend/.venv`（本机系统 Python 3.13 损坏、Anaconda 3.12 不在 PATH）。
- 后端从仓库根目录 `../.env` 与 `backend/.env` 读取配置（`SettingsConfigDict(env_file=("../.env", ".env"))`），与 docker compose 共用根 `.env`；`.env` 不入库。
- Docker 镜像：本机 Docker 镜像源（daocloud 等）对 `minio/minio:latest` 返回 403；本地将已有 `elestio/minio:latest` 重新 tag 为 `minio/minio:latest`，将 `docker.1panel.live/minio/mc:latest` tag 为 `minio/mc:latest` 后 `docker compose up -d` 正常（compose 文件仍写官方镜像名）。
- `docker compose up -d` 验证：`ica-mysql` Healthy、`ica-minio` Healthy、`ica-minio-init` 日志 `Bucket created successfully 'local/insurance-archive'`。
- 依赖核查（`pip-audit` 2026-12-16）：`No known vulnerabilities found`（退出码 0）。
- 依赖许可证扫描（`importlib.metadata`）：主依赖均为 MIT/BSD/Apache-2.0；需关注传递给 `easyofd` 的 `pymupdf==2.2`（AGPL-3.0 或 Artifex 商业双许可）、`pymupdf4llm==2.2` 与 `pymupdf_layout==2.2`（元数据许可证为 UNKNOWN）；仅用于校内毕设本地演示，不对外分发，后续如分发需重新评估或替换 OFD 转换方案。
- `easyofd` 额外拉入 `onnxruntime`、`numpy`、`reportlab`、`pillow`、`pymupdf*` 等较重传递依赖，安装体积与耗时偏高，已在 risk 中记录。
- mypy 不识别 pydantic-settings 无参构造 `Settings()`，在 `get_settings()` 处加定向 `# type: ignore[call-arg]`；测试中同理。
- 验收：`uv run pytest tests/unit -v` 8 passed；`ruff check .` All checks passed；`mypy app` Success（4 files）；uvicorn 启动后 `GET /health` → `{"status":"ok"}`。
