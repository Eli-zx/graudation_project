# 本地环境与镜像注意事项

- **uv 下载超时**：本机 `UV_DEFAULT_INDEX` 指向阿里云镜像，大包（easyofd 传递依赖 onnxruntime/pymupdf 等）反复超时。解决：命令级覆盖 `UV_DEFAULT_INDEX=https://pypi.org/simple UV_CONCURRENT_DOWNLOADS=2 UV_HTTP_TIMEOUT=120 uv sync`（不要改全局配置）。
- **uv 警告**：`VIRTUAL_ENV=...Anaconda\envs\py311 does not match the project environment path .venv` 为无害警告；uv 托管的 CPython 3.12 位于 `backend/.venv`。本机系统 Python 3.13 安装损坏。
- **Docker MinIO 镜像**：本机镜像源对 `minio/minio:latest` 返回 403；本地将已有 `elestio/minio:latest` 重新 tag 为 `minio/minio:latest`，`docker.1panel.live/minio/mc:latest` tag 为 `minio/mc:latest` 后 `docker compose up -d` 正常（`docker-compose.yml` 仍写官方镜像名，不要改成私有镜像源）。
- **asyncmy 2061**：MySQL 8 `caching_sha2_password` 非 TLS 连接报「Public key retrieval is not allowed」，`DATABASE_URL` 必须带 `allow_public_key_retrieval=true`（已写入 `.env.example`）；生产应启用 TLS。
- **配置读取位置**：后端 `Settings` 依次读取 `../.env` 与 `.env`（cwd=backend 时即仓库根 `.env`），与 docker compose 共用根目录 `.env`；`.env` 不入库。
- **许可证提示**：`easyofd` 传递依赖 `pymupdf==2.2`（AGPL-3.0 或商业双许可）等，仅用于校内毕设本地演示；如对外分发需重新评估或替换 OFD 转换方案。
- **依赖安全**：T1 时 `pip-audit` 无已知漏洞。
