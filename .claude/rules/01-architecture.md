# 工程结构与分层

- 仓库布局：`backend/`（FastAPI 后端）、`frontend/`（Vue 3 前端）、根目录 `docker-compose.yml`（MySQL 8 + MinIO）。
- 后端分层与依赖方向：接口层 `app/api` → 应用层 `app/services` → 领域层 `app/domain`（实体/值对象/仓储接口）← 实现 ← 基础设施层 `app/infrastructure`（SQLAlchemy 模型与仓储实现、MinIO 存储实现）。
  - 接口层（FastAPI 路由、Pydantic schema）只做协议转换、参数校验、鉴权入口，不写业务逻辑。
  - 应用层编排用例、事务边界、权限校验，不写核心业务规则。
  - 领域层不导入 FastAPI、SQLAlchemy、minio 等框架/SDK。
  - 仓储/存储接口定义在领域层，实现放在基础设施层，通过依赖注入装配。
- 后端目录：`backend/app/{api,services,domain,infrastructure,core,schemas}`；`backend/tests/{unit,integration}`；`backend/alembic/`。
- 简单配置模块允许简化分层，不强行造值对象/聚合/领域事件。
- 前端不套 DDD：`frontend/src/{api,router,stores,views,components,layouts,utils}`。
- 依赖管理：后端 `uv` + `pyproject.toml`；前端 `npm` + `package.json`。
- 配置集中在 `app/core/config.py`，从环境变量读取；`.env` 不入库，提供 `.env.example`。
- 后端全链路异步：SQLAlchemy 2.0 `AsyncSession` + `asyncmy`；阻塞型库（bcrypt、MinIO SDK、easyofd、openpyxl）一律经 `anyio.to_thread.run_sync` 丢线程池，禁止在协程内直接调用。
- 中间件（MySQL 8、MinIO）由根目录 `docker-compose.yml` 编排；后端 uvicorn、前端 vite 本地运行。
