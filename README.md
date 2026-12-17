# 保险合同电子归档系统

面向保险公司业务人员、理赔人员与客户服务人员的 Web 管理后台，实现合同文件上传、保单编号关联、权限设置和归档检索，支持业务登记、归档状态维护、条件查询、统计看板与 Excel 明细导出。

- 后端：Python 3.12 / FastAPI / SQLAlchemy 2.0（全异步，asyncmy）/ Alembic / MinIO / PyJWT / bcrypt / easyofd / openpyxl
- 前端：Vue 3（JavaScript，Composition API）/ Vite / Element Plus / Axios / Vue Router / Pinia / ECharts（墨蓝·暖纸·黄铜主题）
- 中间件：MySQL 8 + MinIO（由根目录 `docker-compose.yml` 编排，前后端本地运行）

## 目录结构

```text
.
├── backend/                 # FastAPI 后端
│   ├── app/
│   │   ├── api/             # 接口层：路由、依赖注入（协议转换、参数校验、鉴权入口）
│   │   ├── services/        # 应用层：用例编排、事务边界、权限校验、审计
│   │   ├── domain/          # 领域层：枚举、错误码、状态机、实体、仓储/存储接口（不依赖框架）
│   │   ├── infrastructure/  # 基础设施层：SQLAlchemy 模型与仓储、MinIO 存储、OFD 转换、Excel 导出
│   │   ├── schemas/         # Pydantic 请求/响应模型
│   │   ├── core/            # 配置、安全工具、认证依赖、日志、中间件、异常处理
│   │   ├── main.py          # 应用入口（lifespan、中间件、路由）
│   │   └── seed.py          # 幂等初始化脚本（权限点、角色、默认管理员、示例险种）
│   ├── alembic/             # 数据库迁移
│   └── tests/               # unit/（纯逻辑与 Fake 替身）与 integration/（真实 MySQL/MinIO）
├── frontend/                # Vue 3 前端
│   └── src/
│       ├── api/             # 接口封装（Axios 实例、拦截器、各业务模块）
│       ├── components/      # 通用组件（状态标签、原因弹窗、预览弹窗、客户表单、ECharts）
│       ├── composables/     # ECharts 组合式封装
│       ├── layouts/         # 主布局（侧边菜单按权限动态生成）
│       ├── router/          # 路由表与全局守卫
│       ├── stores/          # Pinia 认证状态
│       ├── utils/           # 常量、格式化、下载、上传校验、下钻、状态操作纯函数
│       └── views/           # 登录/注册/改密、档案列表与详情、业务登记向导、统计看板、系统管理
├── .claude/                 # 需求与过程文档（PRD / Spec / tasks / log / Knowledge / rules）
├── docker-compose.yml       # MySQL 8 + MinIO + 初始化桶/测试库
├── .env.example             # 环境变量样例（复制为 .env 使用，.env 不入库）
└── README.md
```

## 快速开始

### 1. 环境要求

- Python 3.12（推荐用 [uv](https://docs.astral.sh/uv/) 管理，`cd backend && uv sync` 会自动创建 `.venv`）
- Node.js 20+ 与 npm
- Docker Desktop（或等价 Docker 引擎）

### 2. 准备环境变量

```bash
cp .env.example .env
```

按 `.env.example` 注释填写真实值，至少替换：

- `MYSQL_*`：MySQL 库名、账号、密码
- `DATABASE_URL`：与 `MYSQL_*` 保持一致，格式 `mysql+asyncmy://<用户>:<密码>@localhost:3306/<库名>?charset=utf8mb4&allow_public_key_retrieval=true`
  （`allow_public_key_retrieval=true` 用于 MySQL 8 `caching_sha2_password` 的非 TLS 本地连接，生产环境应启用 TLS）
- `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`：MinIO 账号（同时用于后端连接）
- `JWT_SECRET_KEY`：至少 32 字节随机串
- `FERNET_KEY`：`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- `ID_HASH_SECRET`：随机串（证件号 HMAC 摘要）
- `ADMIN_PASSWORD`：默认管理员初始密码（**需满足密码策略：至少 8 位且包含字母与数字**）

### 3. 启动中间件

```bash
docker compose up -d
docker compose ps   # 等待 ica-mysql、ica-minio 变为 healthy；ica-minio-init / ica-mysql-init 执行完成后退出
```

`docker compose` 会创建业务库、MinIO 桶，以及供集成测试使用的 `insurance_archive_test` 库。

### 4. 启动后端

```bash
cd backend
uv sync
uv run alembic upgrade head      # 建表（11 张业务表）
uv run python -m app.seed        # 幂等初始化：权限点、4 个预置角色、示例险种、默认管理员
uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- 健康检查：<http://127.0.0.1:8000/health> → `{"status":"ok"}`
- 接口文档：<http://127.0.0.1:8000/docs>（OpenAPI）

### 5. 启动前端

```bash
cd frontend
npm install
npm run dev
```

浏览器访问 <http://localhost:5173>（Vite 将 `/api` 代理到 `http://localhost:8000`）。

### 6. 停止与重置

```bash
# 停止前后端：在各自终端按 Ctrl+C

# 停止中间件（保留 MySQL / MinIO 数据卷）
docker compose down

# 重置全部数据（删除 MySQL 与 MinIO 数据卷，慎用）
docker compose down -v
docker compose up -d
cd backend
uv run alembic upgrade head     # 重新建表
uv run python -m app.seed       # 重新初始化权限、角色、险种与默认管理员
```

重置后已有档案、用户与 MinIO 中的合同文件都会丢失；仅用于本地开发/演示环境。

### 7. 默认管理员

首次启动由种子脚本创建管理员 `admin`（用户名来自 `ADMIN_USERNAME`，密码来自 `.env` 中的 `ADMIN_PASSWORD`，仓库内不保存真实密码）。首次登录会被强制跳转到「修改密码」页，修改后才可进入业务页面。

普通用户可在登录页自行注册，注册后状态为「待审核」，需管理员在「系统管理 → 用户管理」审核并分配角色后方可登录。

## 演示数据

用于让档案列表、检索、统计看板、审计日志、预览下载在本地演示时具备真实体量。前提：已完成「启动中间件 → 启动后端」中的迁移与 `app.seed` 初始化。

```bash
cd backend
uv run python -m app.demo_seed --archives 12000
```

- 默认生成 **12,000 份合同档案**（约 5,600 张保单、4,700 位客户、24 个月登记时间、32,000+ 条状态流转记录、41,000+ 条审计日志），覆盖 4 种档案状态、4 种类别、5 种文件格式、4 种证件类型、10 个险种与用户三态；同时向 MinIO 写入对应的真实小文件（PDF/OFD/JPG/PNG，约 121 MB，耗时约 3 分钟），可在页面实际预览与下载。
- 默认**追加**写入；相同 `--seed`（默认 `20261217`）的演示数据已存在时会中止并提示。可选参数：`--archives N`（1~50000）、`--seed N`、`--reset`。
- `--reset` 会先打印待清理行数，再清空全部业务表（`customers` / `policies` / `contract_archives` / `archive_status_logs` / `audit_logs`）及数据库记录对应的 MinIO 原件与 OFD 预览缓存后重新生成，**保留用户/角色/权限/险种**；该操作不可恢复，会删除原有全部业务数据（包括联调/自建档案），执行前请确认；`ENVIRONMENT=production` 时禁止执行。
- 演示用户：新增 12 个（6 业务 + 2 理赔 + 2 客服 + 1 待审核 + 1 停用），初始密码取环境变量 `DEMO_USER_PASSWORD`（需满足密码策略），未设置则随机生成且不打印；所有演示用户首次登录需改密。未设置环境变量时如需登录演示账号，可由管理员在「用户管理」中重置密码。
- 数据来源与隐私：仅使用公开非敏感数据快照（公开中文姓名语料、公开行政区划代码、公开上市公司简称、通用险种名），详见 [backend/app/demo_data/SOURCE.md](backend/app/demo_data/SOURCE.md)；身份证号/统一社会信用代码按国标校验位随机合成、手机号使用示例号段，未采集任何真实个人隐私数据；合成号码可能偶然与真实号码相同，但不对应任何真实主体。
- 提示：全库超过 10,000 行时，统计看板不带筛选条件导出会返回 `EXPORT_TOO_LARGE`（符合导出上限设计），请加筛选条件后导出。

## 测试与质量门禁

均在仓库根目录执行：

```bash
# 后端
cd backend && uv run pytest tests/ -v
cd backend && uv run pytest --cov=app.domain --cov=app.services --cov-fail-under=80 --cov-report=term-missing
cd backend && uv run ruff check . && uv run mypy app

# 前端
cd frontend && npm test -- --run
cd frontend && npm run lint
cd frontend && npm run build
```

- 后端测试分 `tests/unit`（纯逻辑与内存 Fake，不碰真实 IO）与 `tests/integration`（连接本机 Compose 中的 MySQL 测试库 `insurance_archive_test` 与 MinIO 测试数据，外部依赖不连线上服务）。
- 前端使用 Vitest + jsdom + `@vue/test-utils`。

## 主要功能

| 模块 | 说明 |
| ---- | ---- |
| 认证与账户 | 登录（JWT）、注册（待审核）、首次登录/重置密码强制改密、修改密码、退出登录 |
| 档案检索 | 按保单编号（精确/模糊）、合同名称、状态、险种、投保人/被保险人、完整证件号、登记人、登记/归档时间范围组合查询；分页、排序；筛选条件同步到 URL |
| 保单台账 | 以保单为主线汇总险种、投保人、被保险人、保险期间、归档进度与登记信息；支持保单编号模糊查询、险种/登记人筛选，可跳转合同档案列表精确查看 |
| 档案详情 | 档案与保单/客户信息（证件号脱敏展示）、在线预览（PDF/图片，OFD 自动转 PDF 并缓存）、下载、编辑、删除；状态流转时间线 |
| 状态维护 | 待归档 → 已归档 / 待补正 / 作废；待补正 → 待归档（重新提交）；已归档 → 待归档（退回）；退回补正、退回待归档、作废必须填写原因 |
| 业务登记 | 三步向导：新建保单登记或已有保单补充上传 → 一次上传 1~10 个合同文件（PDF/OFD/JPG/PNG，单文件 ≤ 20 MB）→ 生成档案 |
| 统计看板 | 状态计数卡片、状态分布、险种分布、月度登记/归档趋势、业务人员登记量；图表点击下钻到档案列表；按筛选条件导出 Excel 明细（最多 10000 行，证件号脱敏、防公式注入） |
| 系统管理 | 用户管理（新建/编辑/审核/重置密码）、角色权限配置（admin 角色固定全部权限）、险种字典、审计日志查询 |

## 安全设计要点

- 全站接口（除登录/注册/健康检查）须携带 JWT；每次请求从数据库重新加载用户状态与权限点，停用/改权限即时生效。
- RBAC 五表模型；`require_permission` 统一校验权限点，管理员角色恒有全部权限；待改密用户仅可访问改密、个人信息与登录接口（423 门禁）。
- 证件号以 Fernet 加密存储，另存 HMAC-SHA256 摘要用于精确检索，列表/接口仅返回脱敏值；日志对密码、Token、证件号等字段脱敏。
- 文件上传白名单（扩展名 + 声明 MIME + 魔数/OFD ZIP 根校验）、大小与数量限制、原始文件名清洗，对象键由后端用 UUID 生成。
- 登录、权限变更、档案状态变更、文件上传/预览/下载/删除、统计导出均写审计日志（操作人、时间、对象、结果、IP、request_id）。
- 统一错误响应 `{code, message, request_id}`，不向客户端暴露堆栈；CORS 白名单来自环境变量。

## 常见问题

- **Python 版本**：后端要求 Python 3.12（`pyproject.toml` 中的依赖与 uv 托管环境按 3.12 验证）；请勿用系统 Python 3.13 直接运行。执行 `cd backend && uv sync` 会自动创建 `.venv` 并安装 3.12；若终端出现 `VIRTUAL_ENV ... does not match the project environment path .venv` 警告，属无害提示，可忽略。
- **Docker 未启动 / 中间件没起来**：启动 MySQL、MinIO 前需先打开 Docker Desktop；`docker compose ps` 应看到 `ica-mysql`、`ica-minio` 为 healthy。若报连接被拒绝或 `Can't connect to MySQL server`，先执行 `docker compose up -d` 并等待健康检查通过。
- **端口被占用**：默认端口为 MySQL 3306、MinIO 9000/9001、后端 8000、前端 5173。端口冲突时用 `netstat -ano | findstr :8000`（Windows）或 `lsof -i :8000` 找到占用进程并结束；或改用其他端口启动（如 `uv run python -m uvicorn app.main:app --port 8001`），同时同步修改 `frontend/vite.config.js` 的代理目标与 `.env` 中的地址/`CORS_ORIGINS`。
- **uv 下载超时**：可临时指定官方源 `UV_DEFAULT_INDEX=https://pypi.org/simple UV_CONCURRENT_DOWNLOADS=2 UV_HTTP_TIMEOUT=120 uv sync`。
- **MySQL 报 2061 Public key retrieval is not allowed**：检查 `DATABASE_URL` 是否带 `allow_public_key_retrieval=true`。
- **Docker 拉取 minio 镜像失败**：可将本机已有的 MinIO 镜像重新 tag 为 `minio/minio:latest` 与 `minio/mc:latest` 后再执行 `docker compose up -d`。
- **集成测试失败**：确认 `docker compose ps` 中 MySQL 与 MinIO 为 healthy，且 `ica-mysql-init` 已创建 `insurance_archive_test` 库。
- **日志位置**：后端日志同时输出到控制台与 `backend/logs/app.log`（由 `LOG_FILE` 配置，已加入 `.gitignore`）。

## 过程文档

- 需求与设计：`.claude/prds/`、`.claude/specs/insurance-contract-archive/`（`spec.md`、`tasks.md`、`log.md`）、`.claude/specs/demo-data-seeding/`（演示数据 Spec / tasks / log）
- 开发规范：`.claude/rules/`
- 经验归档：`.claude/knowledge/INDEX.md`
