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

## T2 数据模型与初始 Alembic 迁移

- asyncmy 0.3.0 连接 MySQL 8 的 `caching_sha2_password`（非 TLS）报 2061「Public key retrieval is not allowed」：连接串需加 `allow_public_key_retrieval=true`；已更新 `.env.example`、本地 `.env`、Spec 3.3，并记录此参数仅本地开发用，生产应启用 TLS。
- 本地 `.env` 已更新为带 `allow_public_key_retrieval=true` 的 DATABASE_URL（文件被 `.gitignore` 忽略，不入库）。
- `docker-compose.yml` 新增一次性服务 `mysql-init`：等待 MySQL healthy 后创建 `insurance_archive_test` 并授权给业务账号（幂等），供集成测试使用。
- Alembic 迁移使用异步引擎；`env.py` 每次新建 `Settings()`（环境变量 `DATABASE_URL` 优先于根 `.env`），集成测试通过环境变量把连接串切到 `insurance_archive_test`。
- 自动生成的 `0001_initial.py` 的 `downgrade()` 原先逐条 `DROP INDEX`，MySQL 报 1553（外键依赖的索引不能先删）：改为按子表→父表顺序直接 `DROP TABLE`（索引随表删除）。
- Alembic `env.py` 中 `Settings()` 无参构造同理加定向 `# type: ignore[call-arg]`。
- 集成测试夹具：会话级执行 `alembic upgrade head`，每个用例前 `SET FOREIGN_KEY_CHECKS=0` 后 TRUNCATE 11 张业务表；测试库与开发库 `insurance_archive` 隔离。
- 验收：对 `insurance_archive_test` 执行 `alembic upgrade head` 成功（11 表 + `alembic_version`）；`pytest tests/integration -v` 6 passed（含约束/索引/CHECK/列检查、`compare_metadata` 无差异、downgrade base → upgrade head）；`pytest tests/ -q` 14 passed；`ruff`、`mypy` 通过。

## T3 领域层纯逻辑

- 新增 `app/domain/`：`enums.py`（StrEnum：`ArchiveStatus`/`StatusAction`/`FileCategory`/`IdType`/`UserStatus`/`RoleCode`/`PermissionCode`/`ProductStatus`/`AuditAction`/`AuditResult`/`AuditResourceType`）、`errors.py`（`ErrorCode` + `ERROR_CATALOG`（错误码→HTTP 状态与默认中文提示）+ `AppError`/`DomainError`/`AuthError`/`InfrastructureError`）、`status_machine.py`、`identity.py`、`file_rules.py`。
- 约定：领域层不导入 fastapi/sqlalchemy/pydantic/loguru/minio；仅依赖标准库。
- 密码策略实现为「8~64 字符 + UTF-8 字节数 ≤ 72 + 至少 1 个 ASCII 字母与 1 个数字」，用正则 `[A-Za-z]`/`[0-9]` 判定，避免中文 `isalpha()` 误判。
- 证件号规范化：`id_card`/`passport`/`credit_code` 转大写，`other` 仅去空白；不校验校验位。
- OFD 内容校验：`PK\x03\x04` 头 + `zipfile` 根目录存在 `OFD.xml`（大小写不敏感、不接受嵌套路径的 OFD.xml）。
- `StatusAction.REGISTER` 仅用于登记初始流转记录，不进入 `TRANSITIONS`，对任何现有状态执行都抛 `ARCHIVE_INVALID_TRANSITION`。
- 验收：`pytest tests/unit -q` 114 passed（状态机全组合、脱敏/证件/密码边界、文件魔数与伪造扩展名、错误目录）；`pytest tests/ -q` 120 passed；`ruff`、`mypy app`（15 files）通过。

