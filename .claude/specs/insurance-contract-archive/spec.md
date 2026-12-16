# Spec: 保险合同电子归档系统

> 状态：**已完成**。4 段 Spec 均已确认（第 1 段按用户要求已改为全异步：asyncmy + AsyncSession）；`tasks.md` T1~T26 全部完成并验收；联调收尾与文档归档见 [log.md](log.md) 与 `.claude/knowledge/INDEX.md`。
> 需求依据：[PRD](../../prds/insurance-contract-archive.prd.md)

## 1. 背景与目标 / 范围 / 非目标

见 PRD。本段聚焦系统骨架：架构与部署、数据库物理设计、统一接口契约与权限点清单。

- 范围内：PRD「功能清单」10 项功能，Web 管理后台，Docker Compose 编排 MySQL 8 + MinIO。
- 非目标：理赔/核保/承保/收费、外部系统对接、OCR/全文检索、数据范围隔离、移动端、多租户、保费金额统计。

## 2. 方案与关键决策（含备选与取舍）

| # | 决策 | 选定方案 | 备选与不选理由 |
| - | ---- | -------- | -------------- |
| D1 | 后端 ORM 模式 | SQLAlchemy 2.0 **异步** Session（`AsyncSession`）+ `asyncmy` 驱动；路由、服务、仓储全链路 `async/await` | 同步（PyMySQL + 同步 Session）：FastAPI 需把同步路由丢线程池，与异步中间件/依赖混用易出错；统一异步后 DB/HTTP IO 并发更自然。代价：阻塞型操作必须显式进线程池（见 D14） |
| D2 | 后端分层 | 接口层 `api` → 应用层 `services` → 领域层 `domain`（实体/枚举/领域错误/仓储与存储接口）← 实现 ← 基础设施层 `infrastructure`（SQLAlchemy 仓储、MinIO Storage、OFD 转换、Excel 导出） | 扁平 router+service：四层结构可对应论文「详细设计」章节的架构图；领域层不依赖框架 |
| D3 | 认证方式 | JWT（PyJWT，HS256，默认有效期 8 小时）+ bcrypt；**每个请求由认证依赖重新加载用户状态与权限点** | 纯无状态 JWT（token 内嵌权限）：被停用/权限被收回后 token 仍有效，不满足「权限即时生效」验收项 |
| D4 | 权限模型 | RBAC 五表：`users` / `roles` / `permissions` / `user_roles` / `role_permissions`；用户可多角色，有效权限 = 各角色权限点并集 | 用户单角色字段：五表是标准 RBAC，论文建模更完整，且不增加实现复杂度 |
| D5 | 管理员角色保护 | `admin` 角色固定拥有全部权限点，**不可编辑、不可删除**；其余预置角色（业务人员/理赔人员/客服人员）权限点可在界面配置 | 允许编辑 admin：可能误删 `role:manage` 导致系统永久锁死 |
| D6 | 角色与权限点增删 | 4 个预置角色、预置权限点清单，界面只做「查看权限点 + 配置角色权限点」，不支持新增/删除角色或权限点 | 支持自定义角色/权限点：增加 CRUD 与权限点动态菜单的复杂度，超出 PRD 所需 |
| D7 | 合同档案粒度 | **一条 `contract_archives` 记录 = 一份上传的合同文件**；同一保单可有多条（一保单多文件） | 档案+附件子表：PRD 已确认每份文件独立归档状态，单表即够 |
| D8 | 文件存储 | MinIO 单桶 `insurance-archive`，两个前缀：`contracts/{yyyy}/{mm}/{uuid}`（原件）、`previews/{sha256}.pdf`（OFD 转换缓存）；对象键不含原始文件名 | 双桶：单桶双前缀配置更少，同样可通过桶策略禁止匿名访问 |
| D9 | OFD 预览 | 后端 `easyofd` 将 OFD 转 PDF，转换结果按原件 SHA-256 缓存到 `previews/`；转换失败不缓存，接口返回 `OFD_PREVIEW_FAILED`，前端降级为下载原文件 | 前端 ofd.js 渲染：前端渲染方案兼容性不可控且难做统一鉴权代理 |
| D10 | 业务登记接口拆分 | `POST /policies/register`（JSON，客户+保单）+ `POST /policies/{id}/archives`（multipart，多文件上传）两步；前端用单页向导串联 | 单接口 multipart 混合 JSON 与多文件：接口契约复杂、难以分别校验与回滚 |
| D11 | 状态流转记录 | 独立表 `archive_status_logs` 记录每次流转（from/to/原因/操作人/时间）；`audit_logs` 记录全局审计 | 只靠 audit_logs：详情页查询状态历史要过滤文本，不利于展示与论文「状态维护」建模 |
| D12 | 时间存储 | 数据库 `DATETIME` 统一存 UTC；接口输出 ISO 8601；前端按本地时区展示 | 存本地时间：跨时区/夏令时语义不清 |
| D13 | 对象存储与 DB 一致性 | 先校验文件并计算 SHA-256 → 上传 MinIO → 写 DB；DB 写入失败时删除已上传对象（补偿）；删除档案时先删 DB 记录再删 MinIO 对象，删除对象失败记错误日志并保留审计（孤儿对象可由运维按审计清理） | 分布式事务：过重；演示规模下补偿 + 日志足够 |
| D14 | 异步实现中的阻塞调用 | `AsyncSession` 负责 DB IO；**bcrypt 哈希/校验、MinIO SDK 调用、easyofd 转换、openpyxl 导出**均通过 `anyio.to_thread.run_sync` 交由线程池执行，事件循环不执行阻塞调用；OFD 转换加 `asyncio.Semaphore(2)` 限制并发防内存峰值 | 直接调用同步库：阻塞事件循环；全换异步库（aioboto3/aiomysql 等）：MinIO 官方 SDK 与 easyofd 无异步版本，收益有限 |

## 3. 总体架构与部署拓扑

### 3.1 架构图

```text
浏览器（Vue 3 SPA，Vite dev :5173）
        │  HTTP/JSON + JWT（Authorization: Bearer）  /api/v1 代理到 :8000
        ▼
FastAPI（uvicorn，:8000）
  ├─ 接口层 api/v1       路由、Pydantic 校验、鉴权依赖、统一响应/异常处理
  ├─ 应用层 services     用例编排、事务边界、权限点校验、业务规则
  ├─ 领域层 domain       枚举、领域错误、仓储/存储接口、状态机规则（纯 Python，无框架依赖）
  └─ 基础设施层 infrastructure
       ├─ SQLAlchemy 异步仓储（AsyncSession + asyncmy）──▶ MySQL 8（Docker Compose，:3306，库 insurance_archive）
       ├─ MinIO Storage   ──▶ MinIO（Docker Compose，:9000 API / :9001 控制台）
       ├─ OFD 转换（easyofd）
       └─ Excel 导出（openpyxl）
日志：loguru → 控制台 + logs/app.log（轮转，绑定 request_id，脱敏）
```

### 3.2 仓库结构

```text
Graduation_Project/
  docker-compose.yml          # mysql:8.0、minio、minio-init（建桶）
  .env.example                # 所有环境变量样例（不含真实密钥）
  CLAUDE.md
  .claude/                    # prds / specs / rules / knowledge / adr
  backend/
    pyproject.toml            # uv 管理：fastapi uvicorn sqlalchemy asyncmy alembic
                              # pydantic-settings pyjwt bcrypt loguru minio easyofd openpyxl
                              # 测试：pytest pytest-asyncio httpx pytest-cov
                              # 静态检查：ruff mypy
    alembic.ini  alembic/
    app/
      main.py                 # 应用装配、中间件（request_id）、异常处理、/health
      core/                   # config.py security.py logging.py exceptions.py deps.py
      api/v1/                 # auth users roles permissions products customers policies archives stats audit
      schemas/                # Pydantic 请求/响应模型
      services/               # auth_service user_service policy_service archive_service
                              # file_service stats_service audit_service product_service
      domain/                 # enums.py errors.py status_machine.py entities.py
                              # repositories.py storage.py
      infrastructure/
        db/                   # base.py models.py session.py repositories/*
        storage/              # minio_storage.py
        ofd/                  # converter.py
        export/               # excel.py
      seed.py                 # 初始化：权限点、预置角色、默认管理员、示例险种（幂等）
    tests/
      unit/  integration/  conftest.py
  frontend/
    package.json  vite.config.js  eslint.config.js  vitest.config.js
    src/
      main.js  App.vue
      api/                    # request.js axios 封装 + 各模块 api
      router/                 # 路由 + 守卫（登录态、权限点、403/404）
      stores/                 # pinia：auth（token/用户/权限点/菜单）
      layouts/  views/  components/  utils/  assets/
```

### 3.3 环境变量（`.env.example` 全量列出，真实 `.env` 不入库）

| 变量 | 示例 | 用途 |
| ---- | ---- | ---- |
| `MYSQL_ROOT_PASSWORD` | `change-me-root` | Compose MySQL root 密码 |
| `MYSQL_DATABASE` | `insurance_archive` | 业务库名 |
| `MYSQL_USER` / `MYSQL_PASSWORD` | `archive` / `change-me` | 业务库账号 |
| `DATABASE_URL` | `mysql+asyncmy://archive:change-me@localhost:3306/insurance_archive?charset=utf8mb4&allow_public_key_retrieval=true` | 后端异步连接串（Alembic 亦使用异步引擎；本地非 TLS 连接 MySQL 8 `caching_sha2_password` 需 `allow_public_key_retrieval=true`，生产环境应改用 TLS） |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | `minioadmin` / `change-me-minio` | MinIO 凭证 |
| `MINIO_ENDPOINT` | `localhost:9000` | MinIO 地址（后端内部用） |
| `MINIO_BUCKET` | `insurance-archive` | 存储桶 |
| `MINIO_SECURE` | `false` | 是否 HTTPS |
| `JWT_SECRET_KEY` | `<至少 32 字节随机串>` | JWT 签名密钥 |
| `JWT_EXPIRE_MINUTES` | `480` | token 有效期 |
| `FERNET_KEY` | `<Fernet.generate_key()>` | 证件号对称加密密钥 |
| `ID_HASH_SECRET` | `<随机串>` | 证件号 HMAC-SHA256 摘要密钥 |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / `<强密码>` | 种子脚本创建默认管理员 |
| `CORS_ORIGINS` | `http://localhost:5173` | 允许的前端源（白名单） |
| `MAX_UPLOAD_SIZE_MB` | `20` | 单文件大小上限 |
| `LOG_LEVEL` / `LOG_FILE` | `INFO` / `logs/app.log` | 日志级别与路径 |

启动顺序：`docker compose up -d`（MySQL + MinIO + minio-init 建桶）→ 后端 `uv sync`、`uv run alembic upgrade head`、`uv run python -m app.seed`、`uv run uvicorn app.main:app --reload --port 8000` → 前端 `npm install`、`npm run dev`。

## 4. 数据库设计

库名 `insurance_archive`，InnoDB，字符集 `utf8mb4`，排序规则 `utf8mb4_0900_ai_ci`。所有表含 `id BIGINT AUTO_INCREMENT PRIMARY KEY`（自增主键，除非另注），`created_at DATETIME NOT NULL`、`updated_at DATETIME NOT NULL`（UTC，由应用层写入）。表结构变更全部走 Alembic 迁移。

### 4.1 E-R 关系

```mermaid
erDiagram
    USERS ||--o{ USER_ROLES : "拥有"
    ROLES ||--o{ USER_ROLES : "被分配"
    ROLES ||--o{ ROLE_PERMISSIONS : "包含"
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : "授予"
    CUSTOMERS ||--o{ POLICIES : "作为投保人"
    CUSTOMERS ||--o{ POLICIES : "作为被保险人"
    INSURANCE_PRODUCTS ||--o{ POLICIES : "险种"
    USERS ||--o{ POLICIES : "登记"
    POLICIES ||--o{ CONTRACT_ARCHIVES : "拥有合同文件"
    USERS ||--o{ CONTRACT_ARCHIVES : "登记"
    CONTRACT_ARCHIVES ||--o{ ARCHIVE_STATUS_LOGS : "状态流转"
    USERS ||--o{ ARCHIVE_STATUS_LOGS : "操作"
    USERS ||--o{ AUDIT_LOGS : "产生"
```

- 客户与保单有两层关系：投保人、被保险人（各为 `policies` 的一个外键）。
- 用户与角色、角色与权限点均为多对多。

### 4.2 表结构

#### 4.2.1 `users` 用户表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | BIGINT | PK, AI | |
| username | VARCHAR(50) | NOT NULL, UNIQUE | 登录名，字母数字下划线，3~50 位 |
| password_hash | VARCHAR(255) | NOT NULL | bcrypt 哈希 |
| real_name | VARCHAR(50) | NOT NULL | 姓名 |
| phone | VARCHAR(20) | NULL | 联系电话 |
| status | VARCHAR(20) | NOT NULL, DEFAULT 'pending' | `pending` 待审核 / `active` 启用 / `disabled` 停用 |
| must_change_password | BOOLEAN | NOT NULL, DEFAULT FALSE | 种子管理员、管理员创建/重置密码后为 TRUE |
| created_at / updated_at | DATETIME | NOT NULL | UTC |

索引：`uk_users_username(username)`、`idx_users_status(status)`。
规则：`pending` 与 `disabled` 用户不能登录；审批通过时写角色并置 `active`；不允许停用/删除自己，不允许系统不存在至少一个启用的管理员（服务层校验）。

#### 4.2.2 `roles` 角色表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | INT | PK, AI | |
| code | VARCHAR(50) | NOT NULL, UNIQUE | `business` / `claims` / `service` / `admin` |
| name | VARCHAR(50) | NOT NULL | 业务人员 / 理赔人员 / 客服人员 / 管理员 |
| description | VARCHAR(255) | NULL | |
| is_builtin | BOOLEAN | NOT NULL, DEFAULT TRUE | 预置角色不可删除 |
| created_at / updated_at | DATETIME | NOT NULL | |

#### 4.2.3 `permissions` 权限点表（系统预置，只读）

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | INT | PK, AI | |
| code | VARCHAR(100) | NOT NULL, UNIQUE | 如 `archive:view` |
| name | VARCHAR(50) | NOT NULL | 中文名称 |
| module | VARCHAR(50) | NOT NULL | 分组：归档业务 / 统计 / 系统管理 |
| type | VARCHAR(20) | NOT NULL | `menu` 菜单级 / `action` 操作级 |
| sort_order | INT | NOT NULL, DEFAULT 0 | 展示排序 |
| created_at / updated_at | DATETIME | NOT NULL | |

权限点清单（种子数据）：

| code | 名称 | 类型 | 所属模块 |
| ---- | ---- | ---- | -------- |
| `archive:view` | 合同档案查询 | menu | 归档业务 |
| `archive:create` | 业务登记与上传 | menu | 归档业务 |
| `archive:update` | 编辑档案/保单信息 | action | 归档业务 |
| `archive:status` | 状态维护 | action | 归档业务 |
| `archive:delete` | 删除合同档案 | action | 归档业务 |
| `file:preview` | 在线预览 | action | 归档业务 |
| `file:download` | 文件下载 | action | 归档业务 |
| `stats:view` | 统计看板 | menu | 统计 |
| `stats:export` | 导出统计明细 | action | 统计 |
| `user:manage` | 用户管理 | menu | 系统管理 |
| `role:manage` | 角色权限设置 | menu | 系统管理 |
| `product:manage` | 险种字典管理 | menu | 系统管理 |
| `audit:view` | 审计日志查询 | menu | 系统管理 |

预置角色权限点（种子数据，可在界面调整，`admin` 除外）：

| 角色 | 预置权限点 |
| ---- | ---------- |
| 业务人员 `business` | `archive:view` `archive:create` `archive:update` `archive:status` `archive:delete` `file:preview` `file:download` `stats:view` `stats:export` |
| 理赔人员 `claims` | `archive:view` `file:preview` `file:download` |
| 客服人员 `service` | `archive:view` `file:preview` `file:download` |
| 管理员 `admin` | 全部 13 个权限点（固定，不可修改） |

接口鉴权规则：接口声明所需权限点；用户有效权限 = 所有角色权限点并集；`admin` 角色恒含全部权限点。多个权限点可选任一满足的接口（如角色列表）在接口表中注明。

#### 4.2.4 `user_roles` 用户角色关联表

| 列 | 类型 | 约束 |
| -- | ---- | ---- |
| user_id | BIGINT | PK(组合), FK → users.id |
| role_id | INT | PK(组合), FK → roles.id |

索引：`idx_user_roles_role_id(role_id)`。用户至少一个角色才能在审核/启用后正常使用；删除用户不做物理删除（用 `disabled`）。

#### 4.2.5 `role_permissions` 角色权限关联表

| 列 | 类型 | 约束 |
| -- | ---- | ---- |
| role_id | INT | PK(组合), FK → roles.id |
| permission_id | INT | PK(组合), FK → permissions.id |

索引：`idx_role_permissions_permission_id(permission_id)`。

#### 4.2.6 `customers` 客户表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | BIGINT | PK, AI | |
| name | VARCHAR(100) | NOT NULL | 姓名/机构名称 |
| id_type | VARCHAR(20) | NOT NULL | `id_card` 身份证 / `passport` 护照 / `credit_code` 统一社会信用代码 / `other` 其他 |
| id_number_encrypted | VARCHAR(512) | NOT NULL | 证件号 Fernet 密文 |
| id_number_hash | CHAR(64) | NOT NULL | 证件号 HMAC-SHA256 hex（用于精确检索与去重） |
| id_number_masked | VARCHAR(100) | NOT NULL | 脱敏展示值（写入时生成并存储，接口只返回该列，不解密密文） |
| phone | VARCHAR(20) | NULL | 联系电话 |
| created_by | BIGINT | NOT NULL, FK → users.id | 登记人 |
| created_at / updated_at | DATETIME | NOT NULL | |

索引：`uk_customers_identity(id_type, id_number_hash)`（同类型同证件号唯一 → 复用客户）、`idx_customers_name(name)`。
规则：证件号仅做基础格式校验（长度/字符集，见第 2 段规则表），密文与摘要均不输出到列表接口；接口仅输出脱敏值（保留前 3 位与后 4 位，长度不足 8 位时全部掩码）。客户不物理删除。

#### 4.2.7 `insurance_products` 险种字典表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | INT | PK, AI | |
| code | VARCHAR(50) | NOT NULL, UNIQUE | 险种编码 |
| name | VARCHAR(100) | NOT NULL, UNIQUE | 险种名称 |
| status | VARCHAR(20) | NOT NULL, DEFAULT 'active' | `active` 启用 / `disabled` 停用 |
| created_at / updated_at | DATETIME | NOT NULL | |

规则：仅 `active` 险种可用于新登记保单；已被保单引用的险种只能停用不能删除（本系统不提供删除接口，仅新增/编辑/启停）。种子数据写入若干示例险种（如：定期寿险、重疾险、医疗险、意外险、企业财产险）。

#### 4.2.8 `policies` 保单表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | BIGINT | PK, AI | |
| policy_number | VARCHAR(50) | NOT NULL, UNIQUE | 保单编号 |
| product_id | INT | NOT NULL, FK → insurance_products.id | 险种 |
| policyholder_id | BIGINT | NOT NULL, FK → customers.id | 投保人 |
| insured_id | BIGINT | NOT NULL, FK → customers.id | 被保险人（可与投保人同一客户） |
| effective_date | DATE | NOT NULL | 合同生效日 |
| expiry_date | DATE | NOT NULL | 合同终止日，CHECK `expiry_date >= effective_date` |
| remark | VARCHAR(500) | NULL | 备注 |
| created_by | BIGINT | NOT NULL, FK → users.id | 登记人 |
| created_at / updated_at | DATETIME | NOT NULL | |

索引：`uk_policies_policy_number(policy_number)`、`idx_policies_product_id`、`idx_policies_policyholder_id`、`idx_policies_insured_id`、`idx_policies_created_by`。
规则：保单编号创建后不可修改；仅当该保单下不存在「已归档」合同档案时，允许有 `archive:update` 权限的业务人员修改险种/日期/备注（客户与保单编号不可改）；存在已归档档案时返回 `POLICY_LOCKED_BY_ARCHIVED`。

#### 4.2.9 `contract_archives` 合同档案表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | BIGINT | PK, AI | |
| policy_id | BIGINT | NOT NULL, FK → policies.id | 所属保单 |
| contract_name | VARCHAR(200) | NOT NULL | 合同名称 |
| category | VARCHAR(20) | NOT NULL | `main_contract` 主合同 / `endorsement` 批单 / `attachment` 附件 / `image` 影像件 |
| original_filename | VARCHAR(255) | NOT NULL | 清理后的原始文件名（仅取 basename，仅用于展示与下载文件名） |
| file_ext | VARCHAR(10) | NOT NULL | `pdf` / `ofd` / `jpg` / `jpeg` / `png` |
| mime_type | VARCHAR(100) | NOT NULL | 校验后记录 |
| file_size | BIGINT | NOT NULL | 字节，≤ `MAX_UPLOAD_SIZE_MB` |
| sha256 | CHAR(64) | NOT NULL | 原件 SHA-256（hex） |
| object_key | VARCHAR(255) | NOT NULL, UNIQUE | MinIO 对象键 `contracts/{yyyy}/{mm}/{uuid}` |
| preview_object_key | VARCHAR(255) | NULL | OFD 转换 PDF 的缓存键 `previews/{sha256}.pdf` |
| status | VARCHAR(20) | NOT NULL, DEFAULT 'pending_archive' | `pending_archive` 待归档 / `pending_correction` 待补正 / `archived` 已归档 / `voided` 已作废 |
| registered_by | BIGINT | NOT NULL, FK → users.id | 登记人 |
| registered_at | DATETIME | NOT NULL | 登记时间 |
| archived_at | DATETIME | NULL | 最近一次归档确认时间；**仅 `archived` 状态非空**，离开已归档时置 NULL |
| remark | VARCHAR(500) | NULL | 备注 |
| created_at / updated_at | DATETIME | NOT NULL | |

索引：`idx_archives_policy_id`、`idx_archives_status`、`idx_archives_registered_by`、`idx_archives_registered_at`、`idx_archives_archived_at`、`idx_archives_sha256`、`idx_archives_category`、`idx_archives_status_registered_at(status, registered_at)`（状态+时间统计）。
规则：同一保单下允许多份文件（含同名文件）；不按 SHA-256 强制去重；`archived` 状态禁止编辑/删除，必须先退回。

#### 4.2.10 `archive_status_logs` 档案状态流转记录表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | BIGINT | PK, AI | |
| archive_id | BIGINT | NOT NULL, FK → contract_archives.id | 档案 |
| from_status | VARCHAR(20) | NULL | 初始登记为 NULL |
| to_status | VARCHAR(20) | NOT NULL | 目标状态 |
| action | VARCHAR(30) | NOT NULL | `register` / `archive` / `return_correction` / `resubmit` / `return_to_pending` / `void` |
| reason | VARCHAR(500) | NULL | 原因（退回补正/退回待归档/作废必填） |
| operator_id | BIGINT | NOT NULL, FK → users.id | 操作人 |
| created_at | DATETIME | NOT NULL | 操作时间（UTC） |

索引：`idx_status_logs_archive_id(archive_id)`。

状态机（非法流转一律返回 `ARCHIVE_INVALID_TRANSITION`）：

| action | 允许的 from 状态 | to 状态 | reason |
| ------ | ---------------- | ------- | ------ |
| register | —（登记自动） | pending_archive | 不需要 |
| archive | pending_archive | archived | 不需要 |
| return_correction | pending_archive | pending_correction | **必填** |
| resubmit | pending_correction | pending_archive | 不需要 |
| return_to_pending | archived | pending_archive | **必填** |
| void | pending_archive / pending_correction / archived | voided | **必填** |

`archive` 时写 `archived_at = now`；`return_to_pending` 与从 `archived` 执行 `void` 时清空 `archived_at`；`voided` 为终态不可再流转。

#### 4.2.11 `audit_logs` 审计日志表

| 列 | 类型 | 约束 | 说明 |
| -- | ---- | ---- | ---- |
| id | BIGINT | PK, AI | |
| user_id | BIGINT | NULL, FK → users.id | 未登录操作（注册/登录失败）为 NULL |
| username | VARCHAR(50) | NULL | 操作时用户名快照 |
| action | VARCHAR(50) | NOT NULL | 见下方动作枚举 |
| resource_type | VARCHAR(50) | NOT NULL | `auth` / `user` / `role` / `product` / `policy` / `archive` / `file` / `customer` |
| resource_id | VARCHAR(64) | NULL | 资源 ID 或业务标识 |
| result | VARCHAR(20) | NOT NULL | `success` / `failure` |
| detail | JSON | NULL | 摘要（如状态 from→to、文件名、变更的权限点）；**禁止写入密码、Token、证件号密文/明文等敏感信息** |
| ip_address | VARCHAR(45) | NULL | 客户端 IP |
| request_id | VARCHAR(64) | NULL | 请求追踪 ID |
| created_at | DATETIME | NOT NULL | |

索引：`idx_audit_created_at`、`idx_audit_user_id`、`idx_audit_action`、`idx_audit_resource(resource_type, resource_id)`。

动作枚举：`register`（自助注册）、`login_success`、`login_failure`、`password_change`、`user_create`、`user_update`、`user_approve`、`user_reset_password`、`role_permissions_update`、`product_create`、`product_update`、`product_status`、`policy_register`、`policy_update`、`archive_upload`、`archive_update`、`archive_status`、`archive_delete`、`file_preview`、`file_download`、`stats_export`。

## 5. 接口契约概览

### 5.1 通用约定

- 基础路径 `/api/v1`，JSON 字段统一 `snake_case`。
- 认证：请求头 `Authorization: Bearer <token>`；认证通过后每次请求加载用户状态（`active` 才放行）与权限点集合。
- 分页参数：`page`（默认 1，≥1）、`page_size`（默认 20，1~100）；分页响应 `{"items": [...], "total": n, "page": p, "page_size": s}`。
- 成功响应：HTTP 2xx，体为 `{"code": "OK", "message": "ok", "data": <资源或分页对象>}`。
- 错误响应：HTTP 4xx/5xx，体为 `{"code": "<错误码>", "message": "<中文提示>", "request_id": "<id>"}`；`detail` 仅在需要字段级错误时出现（`VALIDATION_ERROR` 带 `errors: [{field, message}]`）。
- 每个响应头返回 `X-Request-Id`。
- 时间：ISO 8601（UTC，带 `Z`），日期字段 `YYYY-MM-DD`。

### 5.2 错误码（本段涉及部分，第 2 段补齐实现映射）

| HTTP | code | 含义 |
| ---- | ---- | ---- |
| 400 | `VALIDATION_ERROR` | 参数校验失败 |
| 401 | `AUTH_INVALID_CREDENTIALS` | 用户名或密码错误 |
| 401 | `AUTH_TOKEN_INVALID` / `AUTH_TOKEN_EXPIRED` | token 无效/过期 |
| 401 | `AUTH_REQUIRED` | 未登录 |
| 403 | `FORBIDDEN` | 缺少权限点 |
| 403 | `USER_PENDING` / `USER_DISABLED` | 账号待审核/已停用 |
| 404 | `NOT_FOUND` | 资源不存在 |
| 409 | `USERNAME_EXISTS` | 用户名已存在 |
| 409 | `POLICY_NUMBER_EXISTS` | 保单编号已存在 |
| 409 | `ARCHIVE_INVALID_TRANSITION` | 非法状态流转 |
| 409 | `POLICY_LOCKED_BY_ARCHIVED` | 保单下存在已归档档案，禁止修改 |
| 409 | `ADMIN_ROLE_IMMUTABLE` | 管理员角色不可修改 |
| 409 | `LAST_ADMIN_PROTECTED` | 不能停用/移除最后一个启用的管理员 |
| 409 | `CANNOT_DISABLE_SELF` | 不能停用自己 |
| 409 | `USER_NOT_PENDING` | 用户不是待审核状态，不能审核 |
| 409 | `ARCHIVE_NOT_EDITABLE` | 当前状态不允许编辑档案 |
| 409 | `ARCHIVE_NOT_DELETABLE` | 当前状态不允许删除档案 |
| 422 | `EXPORT_TOO_LARGE` | 导出明细超过上限（10000 行），请缩小筛选范围 |
| 422 | `REASON_REQUIRED` | 该操作必须填写原因 |
| 422 | `FILE_TYPE_NOT_ALLOWED` | 扩展名或 MIME 不在白名单 |
| 413 | `FILE_TOO_LARGE` | 单文件超过大小上限 |
| 422 | `FILE_EMPTY` / `FILE_CONTENT_MISMATCH` | 空文件 / 魔数与扩展名不符 |
| 422 | `OFD_PREVIEW_FAILED` | OFD 转换失败，请下载原文件 |
| 423 | `PASSWORD_CHANGE_REQUIRED` | 首次登录/重置后必须先改密（仅允许访问改密与 me 接口） |
| 500 | `INTERNAL_ERROR` | 未预期错误（响应不含堆栈） |

### 5.3 接口清单（概览，请求/响应字段在第 2 段细化）

| 方法 | 路径 | 权限 | 说明 |
| ---- | ---- | ---- | ---- |
| POST | `/auth/register` | 匿名 | 自助注册（用户名、密码、姓名、手机号）→ 待审核 |
| POST | `/auth/login` | 匿名 | 登录取 token：返回 `access_token`、`must_change_password`、用户信息、权限点、角色 |
| GET | `/auth/me` | 登录 | 当前用户信息、角色、权限点、菜单树 |
| PUT | `/auth/password` | 登录 | 修改本人密码（校验原密码，满足策略后清除 `must_change_password`） |
| GET | `/users` | `user:manage` | 用户分页列表（状态、关键字筛选） |
| POST | `/users` | `user:manage` | 管理员创建用户（初始密码，强制下次改密） |
| GET | `/users/{id}` | `user:manage` | 用户详情 |
| PUT | `/users/{id}` | `user:manage` | 修改姓名/手机号/角色/状态 |
| POST | `/users/{id}/approve` | `user:manage` | 审核注册：分配角色并激活 |
| POST | `/users/{id}/reset-password` | `user:manage` | 重置密码（强制下次改密） |
| GET | `/roles` | `user:manage` 或 `role:manage` | 角色列表（含已授权限点） |
| GET | `/permissions` | `role:manage` | 权限点清单（只读） |
| PUT | `/roles/{id}/permissions` | `role:manage` | 全量设置角色权限点；admin 角色返回 `ADMIN_ROLE_IMMUTABLE` |
| GET | `/products` | 登录 | 险种列表（默认仅启用；`include_disabled=true` 供管理页） |
| POST | `/products` | `product:manage` | 新增险种 |
| PUT | `/products/{id}` | `product:manage` | 编辑险种名称/编码 |
| PATCH | `/products/{id}/status` | `product:manage` | 启用/停用险种 |
| GET | `/customers/search` | `archive:create` | 登记时按姓名关键字或完整证件号查找已有客户（脱敏返回） |
| GET | `/policies/lookup` | `archive:create` | 按保单编号查询已有保单（第 3 段补充：已有保单补充上传文件时定位保单），参数 `policy_number`；不存在返回 `404 NOT_FOUND` |
| POST | `/policies/register` | `archive:create` | 业务登记：客户（内联新建/按证件号摘要复用或传已有 `customer_id`）+ 保单 → 返回保单 |
| GET | `/policies/{id}` | `archive:view` | 保单详情（客户脱敏信息 + 合同档案列表） |
| PATCH | `/policies/{id}` | `archive:update` | 修改保单险种/日期/备注（存在已归档档案时拒绝） |
| POST | `/policies/{id}/archives` | `archive:create` | multipart 上传 1~10 个文件 + 每个文件的 `contract_name`/`category`/`remark` → 各生成一条待归档档案 |
| GET | `/archives` | `archive:view` | 条件检索（分页）：见 5.4 |
| GET | `/archives/{id}` | `archive:view` | 档案详情（含状态流转记录、脱敏客户/保单信息） |
| GET | `/archives/registrars` | `archive:view` | 第 3 段补充：登记人筛选项 `[{user_id, real_name}]`（曾登记过档案的用户去重） |
| PATCH | `/archives/{id}` | `archive:update` | 编辑合同名称/类别/备注（仅待归档、待补正） |
| DELETE | `/archives/{id}` | `archive:delete` | 删除档案及 MinIO 对象（仅待归档、待补正） |
| POST | `/archives/{id}/status` | `archive:status` | 状态流转：`{"action": "...", "reason": "..."}` |
| GET | `/archives/{id}/preview` | `file:preview` | 内联预览流：PDF/图片直出；OFD 转 PDF（缓存），失败返回 `OFD_PREVIEW_FAILED` |
| GET | `/archives/{id}/download` | `file:download` | 下载原始文件（`Content-Disposition: attachment`，UTF-8 文件名编码） |
| GET | `/stats/dashboard` | `stats:view` | 四类统计：状态分布、险种分布、按月登记/归档趋势、业务人员登记量；支持与检索一致的时间/险种等筛选 |
| GET | `/stats/archives/export` | `stats:export` | 按检索条件导出明细 Excel（`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`） |
| GET | `/audit-logs` | `audit:view` | 审计日志条件查询（username、action、resource_type、时间范围、分页） |
| GET | `/health` | 匿名 | 健康检查（不计入 `/api/v1` 业务路由亦可） |

### 5.4 归档检索参数（`GET /archives` 与导出共用）

| 参数 | 说明 |
| ---- | ---- |
| `policy_number` + `policy_number_mode` | 保单编号；`mode=exact`（默认）精确匹配，`mode=fuzzy` 包含匹配 |
| `contract_name` | 合同名称包含匹配 |
| `product_id` | 险种（精确） |
| `policyholder_name` / `insured_name` | 投保人 / 被保险人姓名包含匹配 |
| `id_number` | 完整证件号精确匹配（HMAC-SHA256 摘要比对，匹配投保人或被保险人） |
| `status` | 归档状态（可多选，逗号分隔） |
| `registered_by` | 登记人用户 ID |
| `registered_from` / `registered_to` | 登记时间范围（含边界，ISO 8601 或日期） |
| `archived_from` / `archived_to` | 归档时间范围（含边界） |
| `page` / `page_size` | 分页 |
| `sort_by` / `sort_order` | 排序字段：`registered_at`（默认）、`archived_at`；`asc` / `desc`（默认 desc） |

返回列表项字段（脱敏）：`id`、`policy_number`、`contract_name`、`category`、`file_ext`、`file_size`、`status`、`policyholder_name`、`insured_name`、`product_name`、`registered_by_name`、`registered_at`、`archived_at`、`can_preview`、`can_download`。

## 6. 本段决策中需要你确认的「隐含约定」

以下为 PRD 未明说、本段为消除歧义而做的决定，请一并确认（有异议即改 Spec）：

1. 菜单权限 `product:manage` 与险种字典管理页（PRD 写「险种（字典维护）」）。
2. 角色与权限点只做 4 个预置角色 + 预置权限点，界面只配置角色权限点，不支持新增/删除角色与权限点；`admin` 角色权限固定不可改。
3. 合同档案 = 单个上传文件（一档案一文件），删除仅在待归档/待补正状态允许，采用物理删除 + 审计日志留痕。
4. 业务登记拆为「登记保单」与「上传档案」两个接口，前端向导串联。
5. 保单信息仅在下无已归档档案时可修改；保单编号创建后不可改。
6. 管理员创建用户/重置密码后，用户下次登录必须改密（`must_change_password`）。
7. 状态机中 `return_to_pending`（已归档退回）也必填原因。
8. 状态为 `archived` 时才保留 `archived_at`，退回/作废时清空。

---

## 7. 后端详细设计（第 2 段）

### 7.1 分层职责、异步约定与事务边界

| 模块 | 职责 | 禁止 |
| ---- | ---- | ---- |
| `api/v1/*`（接口层） | 路由声明、请求/响应 Pydantic 模型、调用服务、返回统一响应；鉴权依赖声明权限点 | 不写业务规则、不直接访问 DB/MinIO、不 commit |
| `services/*`（应用层） | 用例编排、事务边界（成功 `await session.commit()`）、业务规则校验、调用仓储/存储接口、写审计 | 不依赖 FastAPI Request/Response（只接收纯参数与 `Actor` DTO） |
| `domain/*`（领域层） | 枚举、领域错误基类与错误码、状态机纯函数、证件号校验/脱敏纯函数、仓储与存储 `Protocol` 接口、`Actor`/过滤条件 DTO | 不导入 fastapi / sqlalchemy / pydantic / minio / loguru |
| `infrastructure/*`（基础设施层） | SQLAlchemy 异步模型与仓储实现、MinIO Storage 实现、OFD 转换器、Excel 导出器、Fernet/HMAC 加密器实现（实现 domain 定义的接口） | 不反向依赖 services / api |

**异步硬约定**：

- 全链路 `async def`：路由、依赖、服务、仓储方法均为协程；DB 访问一律 `await session.execute(...)` / `await session.flush()` / `await session.commit()`。
- 引擎：`create_async_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=1800, echo=False)`；`async_sessionmaker(expire_on_commit=False)`；依赖 `get_db()` 提供每请求一个 `AsyncSession`，`finally` 中 `await session.rollback()`（未提交的脏事务回滚，已提交时为空操作）并关闭。
- **阻塞调用一律进线程池**：`await anyio.to_thread.run_sync(func, *args)` 包装 bcrypt、MinIO SDK（put/get/remove/stat）、easyofd 转换、openpyxl 导出、本地临时文件清理中的同步 IO；禁止在协程里直接调用这些同步库。
- OFD 转换另加模块级 `asyncio.Semaphore(2)` 限流，处理完释放。
- 事务边界只在服务层：一个用例 = 一个事务；服务内需要部分失败回滚时用 `async with session.begin_nested()`（嵌套保存点，如 find-or-create 客户）。
- 服务层唯一允许捕获的 DB 异常是 `IntegrityError`（捕获后回滚保存点并转换为对应领域错误或回查）；其它异常原样上抛给全局异常处理器。
- 依赖注入：FastAPI `Depends` 提供 `session`、`storage`（从 `app.state` 取单例）、`settings`、`current_user: Actor`；单元测试直接实例化 service 并注入 Fake 仓储/Fake Storage。

### 7.2 应用装配与生命周期（`app/main.py`、`app/core/config.py`）

- `Settings(BaseSettings)` 字段 = 3.3 全部环境变量 + 校验：`JWT_SECRET_KEY` 长度 ≥ 32、`FERNET_KEY` 能被 `Fernet` 解析、`MAX_UPLOAD_SIZE_MB` 1~100、`CORS_ORIGINS` 解析为列表；缺失必填项启动即抛错（不提供默认密钥）。
- `lifespan`：启动时初始化 loguru → 创建异步引擎与 sessionmaker → 创建 MinIO 客户端并确保桶存在（`bucket_exists` 否则 `make_bucket`，线程池执行）→ 预检加密器；关闭时 `await engine.dispose()`。
- 中间件顺序：CORS（显式源白名单，`allow_credentials=True`）→ RequestId 中间件（见 7.8）→ 访问日志中间件。
- 路由：`/api/v1` 汇总各模块 router；`/health` 返回 `{"status":"ok"}`（不查 DB）；`/docs`、`/openapi.json` 开发环境开放。
- 统一响应：成功 `{"code":"OK","message":"ok","data":...}`（`schemas/common.py` 的 `ApiResponse[T]`）；异常由 7.8 的处理器直接输出错误体。

### 7.3 认证、账号与 RBAC

**密码策略**（Pydantic 校验 + 服务层复核）：8~64 个字符（字节数 ≤ 72 以满足 bcrypt 限制），至少 1 个字母和 1 个数字；bcrypt 工作因子 12；哈希与校验经 `anyio.to_thread.run_sync` 执行。

**JWT**：HS256，`payload = {sub: str(user.id), iat, exp, jti}`（不携带权限，避免权限过期）；有效期 `JWT_EXPIRE_MINUTES`（默认 480）。解码失败区分过期（`AUTH_TOKEN_EXPIRED`）与无效（`AUTH_TOKEN_INVALID`）；缺 token/格式错返回 `AUTH_REQUIRED`。

**登录流程** `POST /auth/login`（`username`、`password`）：

1. 按用户名查用户（用户名 trim；库排序规则不区分大小写）；
2. 用户不存在或密码校验失败 → 统一 `401 AUTH_INVALID_CREDENTIALS`（不区分提示，防用户名枚举），写 `login_failure` 审计（result=failure，username 记录尝试值，不记录密码）；虚拟一次 bcrypt 校验以降低时序差异（可选实现细节）；
3. 密码正确后检查状态：`pending` → `403 USER_PENDING`，`disabled` → `403 USER_DISABLED`（同样写 login_failure 审计）；
4. 成功：签发 token，写 `login_success` 审计；返回 `{access_token, token_type:"bearer", must_change_password, user:{id, username, real_name, phone, roles:[{id,code,name}], permissions:[...] , menus:[...]}}`。

**每请求认证依赖** `get_current_user`：解析 Bearer token → 解码 → 按 `sub` 查用户（每次查库）→ 状态检查（同上错误码）→ 查有效权限：`SELECT DISTINCT p.code FROM permissions p JOIN role_permissions rp ... JOIN user_roles ur ... WHERE ur.user_id=:uid`，若用户拥有 `admin` 角色则权限集 = 全部权限点 code → 组装 `Actor{id, username, real_name, role_codes, permissions: frozenset, must_change_password}`。

**权限依赖** `require_permission(*codes, any_of=False)`：路由显式声明权限点（与 5.3 表一致）；若 `must_change_password=True` 且当前路由不是 `/auth/me`、`/auth/password`、`/auth/login` → `423 PASSWORD_CHANGE_REQUIRED`；权限不足 → `403 FORBIDDEN`。

**账号用例规则**：

| 接口 | 规则 |
| ---- | ---- |
| `POST /auth/register` | 用户名 `^[A-Za-z0-9_]{3,50}$`，重复 → `409 USERNAME_EXISTS`；密码满足策略；姓名 1~50；手机号可选（`^[0-9+\-]{6,20}$`）；创建 `status=pending`、`must_change_password=False`、无角色；写 `register` 审计；返回脱敏用户信息（不能登录） |
| `POST /auth/password`（本人改密） | 校验 `old_password` 与 `new_password`；新密码不得与旧密码相同（`VALIDATION_ERROR`）；校验策略 → 更新哈希、`must_change_password=False`、`updated_at`；写 `password_change` 审计 |
| `GET /auth/me` | 返回当前用户信息、角色、权限点、菜单（见下表） |
| `POST /users`（管理员创建） | 用户名、初始密码（策略）、姓名、手机号、`role_ids`（≥1 且角色存在）；`status=active`、`must_change_password=True`；写 `user_create` 审计 |
| `GET /users` | 分页；筛选 `status`、`keyword`（用户名/姓名包含）；返回不含 `password_hash` |
| `PUT /users/{id}` | 可改 `real_name`、`phone`、`role_ids`、`status`；不能停用自己（`CANNOT_DISABLE_SELF`）；若本次修改会让「启用的管理员」数量归零 → `LAST_ADMIN_PROTECTED`；`role_ids` 可为空但此时不能置 `active`（`VALIDATION_ERROR`）；写 `user_update` 审计（detail 记录变更字段，不记密码） |
| `POST /users/{id}/approve` | 仅 `pending` 用户可审核（否则 `409 USER_NOT_PENDING`）；body `{role_ids}`（≥1）；置 `active` 并写角色；写 `user_approve` 审计 |
| `POST /users/{id}/reset-password` | body `{new_password}`（满足策略）；更新哈希并置 `must_change_password=True`；写 `user_reset_password` 审计 |
| `GET /roles` | 返回 4 个角色及其权限点 code 列表（`admin` 返回全部） |
| `GET /permissions` | 按 `module`、`sort_order` 返回全部权限点（只读） |
| `PUT /roles/{id}/permissions` | body `{permission_ids:[...]}` 全量替换；`admin` 角色 → `409 ADMIN_ROLE_IMMUTABLE`；校验权限点 id 全部存在（否则 `400 VALIDATION_ERROR`）；同一事务内删旧插新；写 `role_permissions_update` 审计（detail 记录 added/removed 的 code 列表） |

**菜单映射**（`/auth/me` 的 `menus` 由有效权限点过滤此表生成，顺序固定）：

| key | 标题 | 前端路由 | 所需权限点 |
| --- | ---- | -------- | ---------- |
| archives | 合同档案 | `/archives` | `archive:view` |
| registration | 业务登记 | `/registration` | `archive:create` |
| stats | 统计看板 | `/stats` | `stats:view` |
| users | 用户管理 | `/system/users` | `user:manage` |
| roles | 角色权限 | `/system/roles` | `role:manage` |
| products | 险种字典 | `/system/products` | `product:manage` |
| audit | 审计日志 | `/system/audit` | `audit:view` |

菜单项结构：`{key, title, path, permission}`（图标由前端按 key 映射）。改密后需重新调用 `/auth/me` 刷新；权限点变更在下一次请求即生效（每请求重新加载）。

**险种字典**（`product_service`）：`GET /products` 默认只返回 `active`，`include_disabled=true` 需 `product:manage`；`POST /products` 校验 `code` `^[A-Za-z0-9_]{2,50}$`、`name` 1~100，code/name 重复 → `409 DUPLICATE_RESOURCE`（该错误码为通用冲突码，第 2 段新增）；`PUT /products/{id}` 同校验；`PATCH /products/{id}/status` body `{status: active|disabled}`，停用不影响已有保单展示；各写对应审计。

### 7.4 业务登记（客户与保单）

**证件号规范化**：去除首尾空白与所有空白字符；`id_card` / `credit_code` 转大写；`passport` 转大写。规范化后按 `id_type` 做基础格式校验（不校验校验位）：

| id_type | 规则 |
| ------- | ---- |
| `id_card` | `^[0-9]{17}[0-9X]$`（18 位） |
| `passport` | `^[A-Z0-9]{5,20}$` |
| `credit_code` | `^[0-9A-Z]{18}$` |
| `other` | `^[A-Za-z0-9\-/]{4,40}$` |

格式不符 → `400 VALIDATION_ERROR`（带字段错误）。姓名 trim 后 1~100 字符；客户手机号可选，规则 `^[0-9+\-]{6,20}$`。

**敏感字段派生**（写入时一次生成，存三列）：

- `id_number_encrypted` = `Fernet(FERNET_KEY).encrypt(规范化证件号.encode()).decode()`；
- `id_number_hash` = `HMAC-SHA256(ID_HASH_SECRET, 规范化证件号)` 的 hex（只对号码本身做摘要，不含 id_type，索引唯一性由 `(id_type, hash)` 组合保证）；
- `id_number_masked`：长度 ≤ 8 → 全部替换为 `*`；否则 `前 3 位 + '*'×(len-7) + 后 4 位`。接口任何响应只返回该脱敏列，永不返回密文/摘要/明文。

**客户复用**：按 `(id_type, id_number_hash)` 查找；已存在则复用原记录（不覆盖姓名/手机号，如传入信息不同仅忽略）；不存在则新建。并发唯一键冲突在嵌套事务中捕获 `IntegrityError` 后回查复用。

**`GET /customers/search`**（`archive:create`）：参数 `keyword`（姓名包含）或 `id_number` + `id_type`（完整证件号精确，经摘要匹配）；至少给一个，否则 `400 VALIDATION_ERROR`；返回最多 20 条 `[{id, name, id_type, id_number_masked, phone}]`。

**`POST /policies/register`**（`archive:create`）请求体：

```json
{
  "policy_number": "P2026121600001",
  "product_id": 1,
  "effective_date": "2026-01-01",
  "expiry_date": "2027-01-01",
  "remark": "可选",
  "policyholder": {"customer_id": 3},
  "insured": {"name": "张三", "id_type": "id_card", "id_number": "360102199001011234", "phone": "13800000000"}
}
```

- `policyholder`/`insured` 为二选一联合：`{customer_id}`（必须存在，否则 `404 NOT_FOUND`）或内联客户信息（走 7.4 证件校验 + 复用/新建）。
- 校验：`policy_number` trim 后 `^[A-Za-z0-9_\-]{4,50}$`；`product_id` 存在且 `active`（否则 `400 VALIDATION_ERROR` / `404 NOT_FOUND`）；`expiry_date >= effective_date`（否则 `400 VALIDATION_ERROR`）；`remark` ≤ 500。
- 同一事务内完成客户复用/新建 + 保单插入；保单编号唯一冲突（预查 + 捕获 `IntegrityError`）→ `409 POLICY_NUMBER_EXISTS`；写 `policy_register` 审计；返回保单详情（脱敏客户）。

**`GET /policies/{id}`**（`archive:view`）：返回保单字段 + 产品 + 投保人/被保险人脱敏信息 + 该保单全部合同档案摘要列表（按登记时间倒序）。

**`PATCH /policies/{id}`**（`archive:update`）：可改 `product_id`（须存在；新险种须 `active`，原险种允许保持不变）、`effective_date`、`expiry_date`、`remark`；若该保单存在任一 `archived` 档案 → `409 POLICY_LOCKED_BY_ARCHIVED`；保单编号与客户不可改；写 `policy_update` 审计。

### 7.5 合同文件上传、存储与预览

**格式白名单与内容识别**（扩展名取小写；声明 MIME 为 multipart 头的 `content_type`，缺失视为 `application/octet-stream`）：

| 扩展名 | 规范 MIME | 魔数/内容校验 | 允许的声明 MIME | 预览方式 |
| ------ | --------- | ------------- | --------------- | -------- |
| `pdf` | `application/pdf` | 前 5 字节 `%PDF-` | `application/pdf`, `application/octet-stream` | 原 PDF 内联流 |
| `ofd` | `application/ofd` | ZIP 头 `PK\x03\x04` 且 zip 根目录含 `OFD.xml`（不区分大小写） | `application/ofd`, `application/octet-stream` | 转 PDF 后内联流 |
| `jpg`/`jpeg` | `image/jpeg` | 前 3 字节 `FF D8 FF` | `image/jpeg`, `application/octet-stream` | 原图内联流 |
| `png` | `image/png` | 前 8 字节 `89 50 4E 47 0D 0A 1A 0A` | `image/png`, `application/octet-stream` | 原图内联流 |

- 扩展名不在白名单或声明 MIME 不在允许集合 → `422 FILE_TYPE_NOT_ALLOWED`。
- 内容与扩展名不符 → `422 FILE_CONTENT_MISMATCH`；空文件 → `422 FILE_EMPTY`；超过 `MAX_UPLOAD_SIZE_MB` → `413 FILE_TOO_LARGE`（**边读边计数**，不信任 `Content-Length`，超限立即中止并清理临时文件）。
- 校验后以**检测结果**为准写 `file_ext` 与 `mime_type`。

**`POST /policies/{id}/archives`**（`archive:create`）multipart 契约：

- 表单字段 `metadata`：JSON 字符串数组，长度 = 文件数（1~10），每项 `{contract_name: str(1~200), category: "main_contract"|"endorsement"|"attachment"|"image", remark?: str(≤500)}`；文件字段 `files` 可重复，顺序与 `metadata` 一一对应。数量不等或为空 → `400 VALIDATION_ERROR`；保单不存在 → `404 NOT_FOUND`。
- 处理流水线（**全部成功才生效**）：
  1. 逐个流式读取到临时文件（`tempfile`，每块 1MB），同步计算大小与 SHA-256，执行上表校验；任一失败 → 清理全部临时文件并返回错误，不上传任何对象；
  2. 逐个 `await to_thread(put_object)` 上传至 `contracts/{UTC yyyy}/{mm}/{uuid4().hex}`，记录 `(object_key, ...)`；上传失败 → 删除已上传对象（补偿）并抛基础设施错误；
  3. 单事务插入 N 条 `contract_archives`（`status=pending_archive`、`registered_by`=当前用户、`registered_at`=now UTC、`archived_at=NULL`、`preview_object_key=NULL`）及 N 条 `archive_status_logs`（`from_status=NULL, to_status=pending_archive, action=register, operator_id`=当前用户）；写每条 `archive_upload` 审计（detail：policy_id、archive_id、original_filename、file_size、sha256 前 12 位）；
  4. 提交失败（如 `IntegrityError`/连接错误）→ 删除本次全部已上传对象（补偿）后重新抛出；
  5. `finally` 清理临时文件。
- 返回新建的档案列表。

**对象键与文件名**：`original_filename` 只做展示：取字符串最后一个 `/` 或 `\` 之后的部分，去除控制字符，截断至 255 字符，空则回退 `unnamed.<ext>`；对象键永不含原始文件名。

**编辑档案** `PATCH /archives/{id}`（`archive:update`）：仅 `pending_archive`、`pending_correction` 允许，否则 `409 ARCHIVE_NOT_EDITABLE`；可改 `contract_name`、`category`、`remark`；写 `archive_update` 审计。

**删除档案** `DELETE /archives/{id}`（`archive:delete`）：仅 `pending_archive`、`pending_correction` 允许，否则 `409 ARCHIVE_NOT_DELETABLE`；顺序：提交 DB 删除（档案行 + 其状态日志，FK 级联或先删日志）→ 线程池删除 MinIO 原件与 `preview_object_key`（若存在）；对象删除失败仅记 ERROR 日志并在审计 detail 标记 `storage_cleanup_failed: true`，不回滚 DB；写 `archive_delete` 审计。

**预览** `GET /archives/{id}/preview`（`file:preview`）：

- PDF/JPG/PNG：线程池 `get_object` → 流式返回（`StreamingResponse`，用 `starlette.concurrency.iterate_in_threadpool` 包装同步读取，分块 64KB）；`Content-Type` 为规范 MIME；`Content-Disposition: inline; filename*=UTF-8''<percent-encoded original_filename>`；响应头 `X-Content-Type-Options: nosniff`、`Cache-Control: no-store, private`。
- OFD：若 `preview_object_key` 非空且对象存在 → 直接流式返回该 PDF（`application/pdf`）；否则：下载原件到临时文件 → 获取信号量（上限 2）→ 线程池执行 `OfdConverter.to_pdf(原路径)`（基础设施层封装 easyofd，具体调用 API 以该库实际接口为准并封装在转换器内部）→ 成功后 `put_object` 到 `previews/{sha256}.pdf`，更新该档案 `preview_object_key` 并提交 → 流式返回；转换异常/产出为空或非 `%PDF-` 开头 → 不写缓存，记 WARNING，返回 `422 OFD_PREVIEW_FAILED`（message 提示改用下载）。转换器实现须在任务中按其文档验证覆盖。
- 审计：`file_preview`（success/failure，detail 含 archive_id、format、converted: bool）；预览审计在开始流式响应前提交。

**下载** `GET /archives/{id}/download`（`file:download`）：流式返回原件；`Content-Disposition: attachment; filename="download.<ext>"; filename*=UTF-8''<percent-encoded original_filename>`；同样的 `nosniff` 与 `no-store` 头；写 `file_download` 审计。

### 7.6 状态维护（`archive_service` + `domain/status_machine.py`）

- `domain/status_machine.py`（纯 Python）：`ArchiveStatus` 枚举、`StatusAction` 枚举、`TRANSITIONS: dict[StatusAction, set[ArchiveStatus]]`、`REASON_REQUIRED: set[StatusAction] = {return_correction, return_to_pending, void}`、`transition(current, action) -> ArchiveStatus`（非法抛 `DomainError("ARCHIVE_INVALID_TRANSITION")`）。
- `POST /archives/{id}/status`（`archive:status`）body `{action, reason?}`：
  1. 开启事务：`SELECT ... FOR UPDATE` 锁定档案行（并发双请求串行化）；不存在 → `404 NOT_FOUND`；
  2. 校验 action 属于 `REASON_REQUIRED` 或其余合法枚举；需要原因时 `reason.strip()` 非空且 ≤ 500，否则 `422 REASON_REQUIRED`；
  3. 领域函数计算目标状态（非法 → `409 ARCHIVE_INVALID_TRANSITION`）；
  4. 更新 `status`、`updated_at`；`archived_at`：目标为 `archived` → 置 now；源为 `archived` 且目标非 `archived` → 置 NULL；
  5. 插入 `archive_status_logs`（from、to、action、trim 后 reason、operator_id、created_at=now）；写 `archive_status` 审计（detail：from、to、action）；
  6. 提交并返回更新后的档案详情（含最新状态历史）。

### 7.7 检索、统计看板与导出

**共用过滤 DTO** `ArchiveFilter`（`domain/filters.py`）：对应 5.4 全部参数；解析规则：日期时间接受 ISO 8601 或 `YYYY-MM-DD`（日期按 UTC 当日 00:00:00 / 23:59:59 边界）；`status` 逗号分隔枚举值；`sort_by` 仅白名单 `registered_at|archived_at`；`sort_order` 仅 `asc|desc`；非法值 `400 VALIDATION_ERROR`。

**`GET /archives`**（`archive:view`）查询实现（SQLAlchemy 2.0）：

- 基础 SELECT：`contract_archives a JOIN policies p ON a.policy_id=p.id JOIN insurance_products pr ON p.product_id=pr.id JOIN customers ph ON p.policyholder_id=ph.id JOIN customers ins ON p.insured_id=ins.id JOIN users u ON a.registered_by=u.id`（投保人/被保险人用 `aliased(Customer)`）。
- 条件：保单编号 exact=`p.policy_number == :v` / fuzzy=`p.policy_number.contains(:v)`（转义 `%` `_`）；合同名称 `a.contract_name.contains(:v)`；`p.product_id ==`；姓名 `ph.name.contains(:v)` / `ins.name.contains(:v)`；证件号 `id_number` 规范化为号码本身 → HMAC 摘要 → `(ph.id_number_hash == :h) | (ins.id_number_hash == :h)`；`status IN`；`registered_by ==`；时间范围 `between`；以上全部 AND 组合，空条件不参与。
- 总数用同条件 `SELECT count(*)`；列表按白名单字段排序 + `id DESC` 作为稳定次序，`limit/offset` 分页。
- 返回字段见 5.4；`can_preview = "file:preview" in actor.permissions`，`can_download` 同理；姓名/脱敏证件号来自客户表 `id_number_masked`（列表不返回证件号本身，除非后续需要；本列表项不包含 `id_number_masked`，详情返回投保人/被保险人脱敏证件号）。

**统计看板** `GET /stats/dashboard`（`stats:view`）参数：`date_from`/`date_to`（按 `registered_at` 过滤）、`product_id`（可选），四组数据共用这些过滤：

| 输出字段 | 统计口径 |
| -------- | -------- |
| `by_status`: `[{status, label, count}]` | 档案按 `status` 分组计数，4 个状态全部返回（无数据为 0） |
| `by_product`: `[{product_id, product_name, count}]` | 按 `policies.product_id` 分组计数，按 count 降序 |
| `monthly`: `[{month:"YYYY-MM", registered, archived}]` | 最近 `months` 个月（参数 `months` 默认 12，1~36）：`registered` 按 `DATE_FORMAT(registered_at,'%Y-%m')` 分组；`archived` 按 `archived_at IS NOT NULL` 的 `DATE_FORMAT(archived_at,'%Y-%m')` 分组；Python 侧补齐缺失月份为 0 |
| `by_registrar`: `[{user_id, real_name, count}]` | 按 `registered_by` 分组计数，按 count 降序 |

下钻映射（前端跳转 `/archives` 并带对应筛选参数）：状态 → `status`；险种 → `product_id`；登记人 → `registered_by`；月度登记 → `registered_from/to` 对应月份；月度归档 → `status=archived` + `archived_from/to` 对应月份。

**导出** `GET /stats/archives/export`（`stats:export`）：参数同 `GET /archives` 的过滤条件（忽略分页）；先 `count`，> 10000 → `422 EXPORT_TOO_LARGE`；查询全部匹配行（按 `registered_at DESC, id DESC`）；在 Python 中构造 openpyxl 工作簿（线程池执行，返回 `BytesIO`）：

- 列：序号、保单编号、合同名称、文件类别、险种、投保人姓名、投保人证件号（脱敏）、被保险人姓名、被保险人证件号（脱敏）、文件名、格式、大小(KB)、归档状态、登记人、登记时间、归档时间、备注。
- 时间按 UTC+8 展示为 `YYYY-MM-DD HH:MM:SS`；对以 `=`、`+`、`-`、`@` 开头的文本单元格前置 `'` 或强制文本格式（防 Excel 公式注入）；工作表名 `合同档案明细`。
- 响应：`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`，`Content-Disposition: attachment; filename*=UTF-8''<percent-encoded 合同档案明细_YYYYMMDDHHMMSS.xlsx>`；写 `stats_export` 审计（detail：行数、过滤条件摘要，不含敏感值）。

### 7.8 错误模型、审计与日志

**异常层次**（`app/core/exceptions.py` + `domain/errors.py`）：

- `AppError(code, message, http_status=400, errors=None)` 基类；`DomainError(AppError)` 表示业务规则/状态错误；`InfrastructureError(AppError, http_status=500, code="INTERNAL_ERROR")` 表示 DB/MinIO/转换/导出基础设施失败（内部细节只进日志）；认证类错误用 `AuthError(AppError)`。
- 处理器映射：
  - `AppError` → 对应 http_status，body `{code, message, request_id}`（`errors` 存在时附带 `errors`）；
  - `RequestValidationError` → `400 VALIDATION_ERROR`，`errors=[{field, message}]`（字段路径拼接，不回显输入值）；
  - `IntegrityError` 未被服务层转换 → 记录 ERROR 日志 → `409 DUPLICATE_RESOURCE`（通用冲突）；
  - `StarletteHTTPException`（路由 404/405）→ `404 NOT_FOUND` / `405 METHOD_NOT_ALLOWED`；
  - 其余 `Exception` → 记录带堆栈 ERROR 日志 → `500 INTERNAL_ERROR`（响应不含堆栈）。
- 错误码完整清单：5.2 表 + 第 2 段新增 `DUPLICATE_RESOURCE`、`METHOD_NOT_ALLOWED`。

**审计**（`audit_service.record(...)`）：

- 成功用例：审计写入与业务操作**同一事务**、同一次 commit（保证原子）；登录失败/注册失败等失败记录单独开启 session 写入并提交（失败不阻断主流程，但记录 ERROR 日志）。
- 字段：`user_id`（匿名 NULL）、`username` 快照、`action`、`resource_type`、`resource_id`、`result`、`detail`（按动作白名单键构造，如 `archive_status`: `{from,to,action}`；`role_permissions_update`: `{added,removed}`；禁止放入密码/Token/证件号/文件内容）、`ip_address`（`request.client.host`）、`request_id`、`created_at`。
- 查询 `GET /audit-logs`（`audit:view`）：筛选 `username`（包含）、`action`、`resource_type`、`result`、`date_from`/`date_to`、分页；按 `created_at DESC, id DESC`。

**日志**（`app/core/logging.py`）：

- loguru：`sys.stderr`（级别 `LOG_LEVEL`）+ `logs/app.log`（`rotation="10 MB"`，`retention="14 days"`，`encoding="utf-8"`，不存在自动建目录）；格式含 `time | level | request_id | module:function | message`；`logger.configure(extra={"request_id": "-"})` + patcher 从 contextvar 注入 `request_id`。
- RequestId 中间件：读取请求头 `X-Request-Id`（仅接受 `[A-Za-z0-9\-]{1,64}`，否则忽略）或生成 `uuid4().hex`；写入 `contextvars.ContextVar`；响应头回写 `X-Request-Id`；请求结束清理。
- 访问日志中间件：记录 `method path status duration_ms user_id request_id`（不记录请求体、查询串中的 `id_number` 等敏感参数，路径已够定位）。
- 禁止入日志清单：密码、JWT、Fernet 密钥、`ID_HASH_SECRET`、完整证件号（含查询参数 `id_number`）、文件字节内容、MinIO 凭证；打印异常堆栈仅入文件日志。
- 关键业务链路：登录、业务登记、文件上传（每文件摘要 sha256 前 12 位、大小、耗时）、状态流转（from→to）、预览/下载（是否触发转换、耗时）、导出（行数、耗时）记 INFO。

### 7.9 种子脚本（`app/seed.py`）

`uv run python -m app.seed`（可重复执行，幂等）：

1. 权限点按 `code` 插入缺失项（已存在则更新 name/module/type/sort_order，不删）；
2. 角色按 `code` 插入缺失项（`is_builtin=True`）；
3. `admin` 角色每次同步为全部权限点；其它角色**仅在其新建时**写入预置权限点（已存在角色不覆盖管理员在界面上的修改）；
4. 默认管理员：若 `username == ADMIN_USERNAME` 的用户不存在且系统中没有任何用户 → 用 `ADMIN_PASSWORD` 创建（`status=active`、`must_change_password=True`、`admin` 角色）；已存在则跳过并打印提示；
5. 示例险种：仅当 `insurance_products` 为空时插入种子险种；
6. 打印各步骤新增/跳过数量（不打印任何密码/密钥）。

### 7.10 第 2 段新增的隐含约定（请确认）

1. 密码策略：8~64 字符、至少含字母和数字；管理员创建/重置密码后强制下一次改密；改密不会使已签发的旧 JWT 立即失效（依赖 8 小时有效期 + 每请求校验用户状态；如需立即失效再加用户级 token 版本号）。
2. 登录提示顺序：先校验密码再判断状态；用户名不存在与密码错误统一 `AUTH_INVALID_CREDENTIALS`。
3. 用户名、证件号规范化：用户名 trim；证件号去空白、身份证/信用代码/护照转大写；格式校验为不校验校验位的正则。
4. 客户信息新增 `id_number_masked` 列（第 1 段 `customers` 表已同步补充），接口只返回脱敏列，不解密密文。
5. 多文件上传为「全部成功或全部失败」，任一文件校验失败则整批拒绝。
6. 导出明细上限 10000 行，超过返回 `EXPORT_TOO_LARGE`。
7. OFD 预览转换并发上限 2（信号量），转换结果按原件 SHA-256 缓存。
8. 新增错误码 `DUPLICATE_RESOURCE`（409 通用冲突）、`METHOD_NOT_ALLOWED`（405）；新增审计动作 `stats_export`。
9. 审计的 `file_preview` 在流式响应开始前记录并提交；失败时也记 failure 审计（如转换失败）。
10. 险种重复（code/name）返回 `409 DUPLICATE_RESOURCE`；已停用险种不用于新登记但历史保单正常展示。

---

## 8. 前端详细设计（第 3 段）

### 8.1 技术栈与目录

- 依赖（`package.json`）：`vue`、`vue-router`、`pinia`、`element-plus`、`@element-plus/icons-vue`、`axios`、`echarts`、`dayjs`；开发依赖：`vite`、`@vitejs/plugin-vue`、`vitest`、`@vue/test-utils`、`jsdom`、`eslint`、`eslint-plugin-vue`、`@eslint/js`。
- `vite.config.js`：开发端口 5173，代理 `/api` → `http://localhost:8000`；配置 `@` 别名指向 `src`。
- 图表直接用 `echarts`，通过组合式函数 `useEChart(elRef, optionRef)` 封装 init/setOption/resize（ResizeObserver）/dispose，不引第三方 Vue 图表包装库。
- 目录：

```text
frontend/src/
  main.js                 # 创建应用、Pinia、Router、Element Plus、v-perm 指令
  App.vue
  api/
    request.js            # axios 实例 + 拦截器（统一解包/错误/401/423）
    auth.js users.js roles.js permissions.js products.js
    customers.js policies.js archives.js stats.js audit.js
  router/index.js         # 路由表 + 全局守卫
  stores/auth.js          # token、用户、角色、权限点、菜单
  layouts/MainLayout.vue  # 侧边菜单 + 顶栏 + 内容区
  views/
    Login.vue Register.vue ChangePassword.vue Forbidden.vue NotFound.vue NoPermission.vue
    ArchiveList.vue ArchiveDetail.vue Registration.vue
    StatsDashboard.vue
    system/UserManagement.vue system/RolePermission.vue
    system/ProductManagement.vue system/AuditLog.vue
  components/
    ArchiveStatusTag.vue CategoryTag.vue ConfirmReasonDialog.vue
    ArchivePreviewDialog.vue CustomerFormFields.vue EChart.vue
  composables/useEChart.js
  utils/constants.js formatting.js download.js
  assets/styles.css
```

### 8.2 路由表与守卫

| 路径 | 视图 | 访问要求（meta） | 说明 |
| ---- | ---- | ---------------- | ---- |
| `/login` | Login.vue | `public: true` | 已登录访问则重定向 `/` |
| `/register` | Register.vue | `public: true` | 自助注册页 |
| `/` | MainLayout | `requiresAuth: true` | 重定向到当前用户第一个可用菜单；无任何菜单 → `/no-permission` |
| `/archives` | ArchiveList.vue | 权限 `archive:view` | 合同档案检索列表 |
| `/archives/:id` | ArchiveDetail.vue | 权限 `archive:view` | 档案详情与状态维护 |
| `/registration` | Registration.vue | 权限 `archive:create` | 业务登记向导（新建保单 / 已有保单补充上传） |
| `/stats` | StatsDashboard.vue | 权限 `stats:view` | 统计看板 |
| `/system/users` | system/UserManagement.vue | 权限 `user:manage` | 用户管理 |
| `/system/roles` | system/RolePermission.vue | 权限 `role:manage` | 角色权限设置 |
| `/system/products` | system/ProductManagement.vue | 权限 `product:manage` | 险种字典管理 |
| `/system/audit` | system/AuditLog.vue | 权限 `audit:view` | 审计日志 |
| `/change-password` | ChangePassword.vue | `requiresAuth: true` | 修改密码；首次登录/被重置后强制停留 |
| `/403` `/404` `/no-permission` | 对应页面 | `requiresAuth: true` | 无权限/未找到/无可用菜单 |

**全局守卫** `router.beforeEach(async (to) => ...)`：

1. `meta.public` 路由：已登录（store 有 token）且访问 `/login`、`/register` → 重定向 `/`；否则放行。
2. 需要登录且无 token → `{ path: '/login', query: { redirect: to.fullPath } }`。
3. 有 token 但 `authStore.loaded === false` → `await authStore.fetchMe()`；失败（401/网络）→ `logout()` 并跳登录。
4. `authStore.user.must_change_password === true` 且目标不是 `/change-password` → 重定向 `/change-password`。
5. `to.meta.permission` 存在且 `!authStore.hasPermission(to.meta.permission)` → `/403`。
6. `afterEach` 设置 `document.title = "${to.meta.title || ''} - 保险合同电子归档系统"`。

**Pinia `stores/auth.js`**：

- state：`token`（初始化读 `localStorage['ica_token']`，变更时同步写/删）、`user`（null）、`roles`、`permissions`（数组）、`menus`（数组）、`loaded`（bool）。
- getters：`hasPermission(code)`（`permissions.includes(code)`）、`isLoggedIn`。
- actions：`login({username, password})`（POST `/auth/login` → 保存 token 与返回的用户/角色/权限点/菜单，`loaded=true`）；`fetchMe()`（GET `/auth/me` 刷新全部）；`logout()`（清 token 与 state）；`changePassword(payload)`（PUT `/auth/password`，成功后 `fetchMe()` 刷新状态）。
- `v-perm="'archive:status'"` 自定义指令：无该权限时从 DOM 移除元素；`v-perm:any="['a','b']"` 为任一满足。

**Axios 封装 `api/request.js`**：

- 实例 `baseURL: '/api/v1'`，`timeout: 15000`（上传/导出单独传 60000）；请求拦截器：有 token 时加 `Authorization: Bearer <token>`。
- 响应拦截器：成功返回 `response.data.data`；二进制响应（`responseType: 'blob'`）直接返回 `response`。
- 错误归一化为 `ApiError{code, message, errors, status}`：
  - 401 且非登录接口 → 清除登录态，跳 `/login?redirect=当前路径`，并提示「登录已失效，请重新登录」；
  - 401 `AUTH_INVALID_CREDENTIALS`、403 `USER_PENDING`/`USER_DISABLED`（登录接口返回）→ 抛出由登录页展示；
  - 423 `PASSWORD_CHANGE_REQUIRED` → 跳 `/change-password`；
  - 其它错误默认 `ElMessage.error(message)`，抛出 `ApiError` 供页面按需追加处理（如 `VALIDATION_ERROR` 的 `errors` 映射到表单项）；请求配置 `silent: true` 时拦截器不弹默认提示；
  - Blob 请求失败时：若 `response.data` 为 Blob，先 `await blob.text()` 解析 JSON 错误体再走上述归一化。
- 二进制工具 `utils/download.js`：`saveBlob(blob, filename)`（a 标签 + `URL.createObjectURL` + revoke）、`openBlobPreview(blob)` 返回可 revoke 的 objectURL。

### 8.3 API 模块映射（`src/api/*.js`，一一对应 5.3 接口）

| 文件 | 方法 → 接口 |
| ---- | ----------- |
| `auth.js` | `register`→POST `/auth/register`；`login`→POST `/auth/login`；`getMe`→GET `/auth/me`；`changePassword`→PUT `/auth/password` |
| `users.js` | `listUsers`→GET `/users`；`createUser`→POST `/users`；`updateUser`→PUT `/users/{id}`；`approveUser`→POST `/users/{id}/approve`；`resetPassword`→POST `/users/{id}/reset-password` |
| `roles.js` | `listRoles`→GET `/roles`；`updateRolePermissions`→PUT `/roles/{id}/permissions` |
| `permissions.js` | `listPermissions`→GET `/permissions` |
| `products.js` | `listProducts(includeDisabled)`→GET `/products`；`createProduct`；`updateProduct`；`updateProductStatus` |
| `customers.js` | `searchCustomers(params)`→GET `/customers/search` |
| `policies.js` | `lookupPolicy(policy_number)`→GET `/policies/lookup`；`registerPolicy`→POST `/policies/register`；`getPolicy(id)`→GET `/policies/{id}`；`updatePolicy(id, data)`→PATCH `/policies/{id}`；`uploadArchives(policyId, formData)`→POST `/policies/{policyId}/archives`（timeout 60000） |
| `archives.js` | `listArchives(params)`→GET `/archives`；`listRegistrars()`→GET `/archives/registrars`；`getArchive(id)`→GET `/archives/{id}`；`updateArchive(id, data)`→PATCH `/archives/{id}`；`deleteArchive(id)`→DELETE `/archives/{id}`；`changeStatus(id, {action, reason})`→POST `/archives/{id}/status`；`previewArchive(id)`→GET `/archives/{id}/preview`（blob，timeout 60000）；`downloadArchive(id)`→GET `/archives/{id}/download`（blob） |
| `stats.js` | `getDashboard(params)`→GET `/stats/dashboard`；`exportArchives(params)`→GET `/stats/archives/export`（blob，timeout 60000） |
| `audit.js` | `listAuditLogs(params)`→GET `/audit-logs` |

### 8.4 布局与通用组件

- **MainLayout.vue**：`el-container`；左侧 `el-menu`（可折叠）数据来自 `authStore.menus`，按 `key` 映射图标（archives→Files、registration→UploadFilled、stats→DataAnalysis、users→User、roles→Key、products→Collection、audit→Document），系统管理四项归入子菜单分组「系统管理」，其余为一级菜单；顶栏左侧折叠按钮 + 当前页标题，右侧 `el-dropdown`（当前用户姓名 + 「修改密码」→ `/change-password`、「退出登录」→ `logout()` 后跳 `/login`）；主区域 `<router-view>`，页面容器统一内边距与卡片间距。
- **ArchiveStatusTag.vue**：props `status`；映射：`pending_archive` 待归档（`warning`）、`pending_correction` 待补正（`danger`）、`archived` 已归档（`success`）、`voided` 已作废（`info`）。
- **CategoryTag.vue**：`main_contract` 主合同 / `endorsement` 批单 / `attachment` 附件 / `image` 影像件。
- **ConfirmReasonDialog.vue**：props `modelValue`、`title`、`actionLabel`、`loading`；`el-dialog` 内必填 `el-input type="textarea"`（maxlength 500、show-word-limit、trim 后非空校验），确认 emit `confirm(reason)`；取消 emit `update:modelValue(false)`。
- **ArchivePreviewDialog.vue**：props `modelValue`、`archive`（id、contract_name、file_ext）；打开时调用 `previewArchive(id)` 获取 blob：`pdf` → `URL.createObjectURL(blob)` 赋给 `iframe :src`；`jpg/jpeg/png` → 赋给 `img :src`；加载中 `v-loading`；接口返回 `OFD_PREVIEW_FAILED` 或加载失败 → 在弹窗内展示提示与「下载原文件」按钮（调用 `downloadArchive`）；关闭或切换时 `URL.revokeObjectURL` 释放。弹窗尺寸约 80% 宽高，标题为合同名称。
- **CustomerFormFields.vue**：props `modelValue`（`{customer_id} | {name, id_type, id_number, phone}`）、`label`（投保人/被保险人）；radio 切换「选择已有客户 / 新建客户」；已有模式：`el-select` 远程搜索（输入姓名关键字或完整证件号 + 证件类型，调用 `searchCustomers`，选项显示 `姓名（证件类型 脱敏证件号）`）；新建模式：姓名、证件类型 select（4 项）、证件号码 input、联系电话（选填）；前端只做必填与非空校验，格式校验以后端返回的 `errors` 展示。
- **EChart.vue + useEChart.js**：props `option`、`loading`、`height`；`onMounted` 初始化、`watch(option)` 更新、ResizeObserver 自适应、`onBeforeUnmount` dispose；点击事件透传 emit `chart-click(params)`。
- **utils/constants.js** 集中维护：状态/类别/证件类型/文件格式/角色 code/审计动作/资源类型的 `label` 与 tag 类型、状态机按钮配置表（status → 可用 action 列表及是否需要原因）、审计动作中文名。

### 8.5 页面详细设计

#### 8.5.1 登录页 `/login`（Login.vue）

- 居中卡片布局：系统标题「保险合同电子归档系统」；表单 `username`、`password`（`show-password`，回车提交）；按钮「登录」；底部链接「没有账号？注册」→ `/register`。
- 校验：两项必填；提交中按钮 loading 防重复；登录成功：若 `must_change_password` → 跳 `/change-password`，否则 `router.replace(route.query.redirect || '/')`；失败直接展示后端 `message`（如「用户名或密码错误」「账号待管理员审核」）。

#### 8.5.2 注册页 `/register`（Register.vue）

- 表单：`username`（3~50 位字母数字下划线）、`password`、`confirm_password`（一致校验）、`real_name`、`phone`（选填）；前端校验密码策略（8~64 位且含字母和数字）与确认一致。
- 提交 POST `/auth/register` → `ElMessage.success('注册成功，请等待管理员审核后登录')` → 跳 `/login`。用户名重复等错误展示后端消息。

#### 8.5.3 修改密码 `/change-password`（ChangePassword.vue）

- 表单：`old_password`、`new_password`、`confirm_password`；校验新密码策略且不同于旧密码、两次一致。
- 当 `authStore.user.must_change_password` 为真时，顶部显示 `el-alert`（warning）「首次登录或密码已被重置，请先修改密码」。
- 提交 → `authStore.changePassword` → 成功提示并 `router.replace('/')`；失败展示后端消息。

#### 8.5.4 合同档案列表 `/archives`（ArchiveList.vue）

- 顶部筛选卡片（`el-form inline`，支持展开/收起）：
  - 保单编号 input + 匹配方式 `el-select`（精确 default / 模糊）；
  - 合同名称 input；
  - 险种 `el-select`（options 来自 `listProducts()` 启用险种，可清空）；
  - 投保人姓名 input；被保险人姓名 input；
  - 证件号 input（placeholder「完整证件号，精确查询」）；
  - 归档状态 `el-select multiple collapse-tags`（4 状态）；
  - 登记人 `el-select`（options 来自 `listRegistrars()`，可清空）；
  - 登记时间范围、归档时间范围（`el-date-picker type="datetimerange"`，value-format ISO）；
  - 按钮：查询（primary）、重置；右侧「业务登记」按钮（`v-perm="'archive:create'"` → `/registration`）。
- 表格列：保单编号、合同名称、文件类别、格式、状态（StatusTag）、投保人、被保险人、险种、登记人、登记时间、归档时间、操作列（「详情」→ `/archives/:id`；「预览」`v-perm="'file:preview'"` 且 `row.can_preview` → 打开预览弹窗；「下载」`v-perm="'file:download'"` 且 `row.can_download` → `downloadArchive` + `saveBlob` 原始文件名）。
- 分页：`el-pagination`（total、current-page、page-size、page-sizes `[10,20,50,100]`，layout `total, sizes, prev, pager, next, jumper`）；表格 `sortable="custom"` 的登记时间/归档时间列触发后端排序（`sort_by`/`sort_order`）。
- URL 查询同步：页面初始化从 `route.query` 还原全部筛选与分页（用于统计看板下钻、详情返回保持条件）；点击查询/翻页时 `router.replace({ query })`；重置清空到默认。
- 空数据展示 `el-empty`；加载 `v-loading`。

#### 8.5.5 档案详情 `/archives/:id`（ArchiveDetail.vue）

- 加载 `getArchive(id)`；`el-descriptions` 分区展示：
  1. 档案信息：合同名称、文件类别、状态（StatusTag）、原始文件名、格式、大小（KB/MB）、SHA-256（等宽字体）、备注、登记人、登记时间、归档时间；
  2. 保单与客户信息：保单编号、险种、生效日/终止日、投保人与被保险人（姓名、证件类型、脱敏证件号、联系电话）。
- 操作区按钮按「状态机按钮配置表」与权限渲染：
  - 「预览」「下载」（`file:preview` / `file:download`）；
  - 「编辑」（`v-perm="'archive:update'"`，仅待归档/待补正显示）→ 编辑对话框（合同名称、文件类别、备注）→ PATCH → 刷新；
  - 状态按钮（`v-perm="'archive:status'"`）：待归档 → [归档确认、退回补正、作废]；待补正 → [补正提交、作废]；已归档 → [退回待归档、作废]；已作废 → 无。不需要原因的 action 用 `ElMessageBox.confirm`；需要原因（退回补正/退回待归档/作废）弹 `ConfirmReasonDialog` → POST `/archives/{id}/status` → 成功 `ElMessage.success` + 刷新页面数据与状态历史；
  - 「删除」（`v-perm="'archive:delete'"`，仅待归档/待补正）→ `ElMessageBox.confirm`（提示不可恢复）→ DELETE → 成功返回列表。
- 状态流转记录：`el-timeline` 按时间倒序展示每条 log：时间、操作人、动作中文、`待归档 → 已归档`、原因（如有）。

#### 8.5.6 业务登记 `/registration`（Registration.vue）

- 顶部 `el-steps`（3 步）：① 客户与保单信息 → ② 上传合同文件 → ③ 完成。
- **第 1 步**：顶部 `el-radio-group` 选择模式：「新建保单登记」/「已有保单补充上传」。
  - 已有保单模式：保单编号 input + 「查询保单」→ GET `/policies/lookup`；成功显示保单摘要卡片（保单编号、险种、投保人、被保险人、生效/终止日）→ 「下一步」进入第 2 步（携带 policy_id）；`404` 提示「未找到该保单」。
  - 新建保单模式：保单信息表单（保单编号、险种 select（启用）、保险期间生效日/终止日（`el-date-picker type="date"`，前端校验终止日 ≥ 生效日）、备注）+ 投保人、被保险人两个 `CustomerFormFields`；「下一步」→ POST `/policies/register`；成功保存返回的 policy 与 id 进入第 2 步；`409 POLICY_NUMBER_EXISTS` 时提示「保单编号已存在，如为该保单补充文件请切换到“已有保单补充上传”」。
- **第 2 步**：`el-upload`（drag、multiple、`:auto-upload="false"`、`accept=".pdf,.ofd,.jpg,.jpeg,.png"`、`v-model:file-list`）；每选中一个文件生成一行元数据表单：合同名称（默认文件名去扩展名，可编辑，必填 1~200）、文件类别 select（默认主合同）、备注（选填）；文件行可移除。前端校验：1~10 个文件、扩展名白名单、单文件 ≤ 20MB（超限给出行级错误并拒绝加入列表）；显示文件大小与格式。提交：按文件顺序构建 `FormData`（`metadata` = JSON 数组，`files` 依次 append 原始 File）→ `uploadArchives(policyId, formData)`；成功 → 第 3 步；失败（如 `FILE_CONTENT_MISMATCH`/`FILE_TYPE_NOT_ALLOWED`）→ 保持当前步骤并展示后端消息与具体文件名（如后端 message 包含），用户移除问题文件后重试。
- **第 3 步**：展示成功结果（本次生成的档案列表：合同名称、类别、状态、详情链接）；按钮「查看档案」（→ 列表或首个详情）、「再登记一份保单」（重置到第 1 步并清空状态）。

#### 8.5.7 统计看板 `/stats`（StatsDashboard.vue）

- 筛选区：登记时间范围（date range）、险种 select（启用+停用全部？用 `listProducts(true)` 供筛选历史保单，可选）、趋势月数 select（6/12/24，默认 12）；「查询」；右侧「导出明细」按钮（`v-perm="'stats:export'"` → `exportArchives({date_from,date_to,product_id})` → `saveBlob`）。
- 顶部 4 个统计卡片（由 `by_status` 计算）：档案总数、待归档、已归档、待补正/已作废（或分别 4 卡片：待归档 / 待补正 / 已归档 / 已作废）。
- 图表区 2×2 网格（每个 `EChart` 卡片，含标题与加载/空态）：
  1. 归档状态分布（环形饼图，点击扇区 → `/archives?status=<status>`）；
  2. 险种分布（柱状图，点击柱 → `/archives?product_id=<id>`）；
  3. 月度登记/归档趋势（折线图双系列：本月登记数、本月归档数，点击数据点 → `/archives?...` 对应月份筛选）；
  4. 业务人员登记量（横向柱状图，点击 → `/archives?registered_by=<user_id>`）。
- 下钻按 7.7 映射表拼装查询参数跳转 `/archives`；图表配色统一取自 `utils/constants.js` 的 `CHART_COLORS`；窗口尺寸变化自适应。

#### 8.5.8 用户管理 `/system/users`（UserManagement.vue）

- 筛选：状态 select（全部/待审核/启用/停用）、关键字 input（用户名/姓名）、查询/重置；右侧「新建用户」按钮。
- 表格列：用户名、姓名、手机号、角色（el-tag 列表）、状态（待审核 warning / 启用 success / 停用 info）、创建时间、操作（编辑；待审核行显示「审核」；「重置密码」）。
- 新建对话框：用户名、初始密码、姓名、手机号、角色多选（options 来自 `listRoles()`）；提交 POST `/users`；提示「已创建，用户首次登录需修改密码」。
- 审核对话框：只读展示用户信息 + 角色多选（必选 ≥1）→ POST `/users/{id}/approve`。
- 编辑对话框：姓名、手机号、角色多选、状态 select（启用/停用）→ PUT `/users/{id}`；后端返回 `LAST_ADMIN_PROTECTED`/`CANNOT_DISABLE_SELF` 时展示其 message。
- 重置密码对话框：新密码 + 确认 → POST `/users/{id}/reset-password`；提示「重置成功，用户下次登录需修改密码」。
- 分页；操作成功后刷新列表；表格 `v-loading`。

#### 8.5.9 角色权限 `/system/roles`（RolePermission.vue）

- 左右布局：左侧角色列表（4 个角色卡片：名称、code、描述、当前权限点数量；`admin` 显示「固定全部权限」标签）；
- 右侧权限点配置：按 `module` 分组的 `el-checkbox-group`（每项显示权限点名称 + code，menu/action 用不同小标签）；选中角色为 `admin` 时全部勾选且禁用，并显示 `el-alert`「管理员角色固定拥有全部权限，不可修改」；
- 「保存」按钮（非 admin 角色可用）：`ElMessageBox.confirm` 确认后 PUT `/roles/{id}/permissions`（传选中权限点 id 数组）→ 成功提示「保存成功，权限变更将在用户下次操作时生效」并刷新；
- 页面加载时并行调用 `listRoles()` 与 `listPermissions()`。

#### 8.5.10 险种字典 `/system/products`（ProductManagement.vue）

- 表格列：险种编码、名称、状态（启用 success/停用 info）、更新时间、操作（编辑、启用/停用）。数据来自 `listProducts(true)`。
- 「新增险种」对话框（编码、名称）→ POST；「编辑」对话框（编码、名称）→ PUT；启用/停用二次确认 → PATCH status；成功后刷新列表，错误展示后端 message。

#### 8.5.11 审计日志 `/system/audit`（AuditLog.vue）

- 筛选：用户名、动作（`AUDIT_ACTIONS` 中文映射下拉）、资源类型、结果（成功/失败）、时间范围；查询/重置。
- 表格列：时间、用户名、动作、资源类型、资源 ID、结果（success/failure tag）、详情（`el-table` 展开行展示格式化 JSON 或摘要文本）、IP、request_id；分页；只读无操作列。

#### 8.5.12 异常页

- `/403`：「无权访问该页面」+ 返回首页按钮；`/404`：「页面不存在」+ 返回首页；`/no-permission`：「当前账号未分配可用功能，请联系管理员」。

### 8.6 展示与交互约定

- 常量集中：所有中文枚举名称、tag 类型、状态机按钮配置（status → `[{action, label, needReason, confirmText}]`）、图表配色只在 `utils/constants.js` 定义，页面不写魔法字符串。
- 时间显示统一 `dayjs(iso).format('YYYY-MM-DD HH:mm:ss')`（本地时区）；提交时间筛选统一转 ISO 8601 传给后端。
- 文件大小显示：<1024 KB 显示 `x KB`，否则 `x.xx MB`（保留 2 位小数）。
- 表单提交按钮 loading 防重复提交；删除/作废/退回/启停等操作均有二次确认；错误提示除全局拦截外，表单字段错误优先显示在后端 message（Element Plus 无字段级映射时用 `ElMessage.error`）。
- 所有列表页空状态使用 `el-empty`（「暂无数据」或「没有符合条件的结果」）。
- 页面视觉按 `.claude/rules/03-frontend-ui.md`：统一筛选卡片 + 内容卡片、统一间距与栅格、主色使用 Element Plus 默认主题色，不引入额外 UI 库。

### 8.7 前端测试计划（Vitest + @vue/test-utils + jsdom）

- 单元测试：
  - `utils/constants.js`：状态机按钮配置与后端状态机一致（4 状态 × 合法 action 全表用例）；
  - `utils/download.js`：`saveBlob` 创建并释放 objectURL（mock URL API）；
  - `stores/auth.js`：`hasPermission`、`login`/`fetchMe`/`logout` 状态流转（mock api 模块）；
  - `router` 守卫：未登录跳转、must_change_password 强制跳转、无权限跳 403（mock authStore）；
  - 组件：`ArchiveStatusTag`（4 状态渲染）、`ConfirmReasonDialog`（空原因阻止提交、填写后 emit）、`CustomerFormFields`（模式切换与字段切换）、`Registration` 的前端文件校验函数（数量/扩展名/大小，抽为纯函数便于单测）。
- 不把浏览器 E2E 自动化作为门禁；DoD 阶段用浏览器工具人工验证主流程（登录→登记→上传→检索→状态流转→统计→角色权限）。

### 8.8 第 3 段新增约定 / 接口补充（请确认）

1. **后端补充两个接口**（已同步进 5.3 接口清单）：`GET /archives/registrars`（`archive:view`，登记人筛选下拉选项）；`GET /policies/lookup?policy_number=`（`archive:create`，已有保单补充上传时定位保单，不存在返回 404）。
2. 业务登记页支持「新建保单登记」与「已有保单补充上传」两种模式，避免登记中断后保单无法继续上传文件。
3. 预览/下载/导出均通过带 JWT 的 Axios 请求获取 Blob，预览在弹窗内以 `iframe`（PDF）或 `img` 展示，不直接暴露文件 URL；OFD 预览失败时弹窗内提供下载降级按钮。
4. 列表页筛选条件与分页同步到 URL query，支持统计看板下钻与返回保持条件。
5. 新增前端依赖 `dayjs`、`@vue/test-utils`、`jsdom`；图表直接用 `echarts` 封装 `EChart.vue`，不引入 Vue 图表包装库。
6. 权限按钮通过 `v-perm` 指令控制渲染，后端仍为权限校验的唯一权威。
7. 险种筛选与看板支持下拉加载全部险种（含停用，`listProducts(true)`），新登记仅可选启用险种。

---

## 9. 测试计划（第 4 段）

### 9.1 测试分层与工具

| 层 | 工具 | 范围 | 依赖 |
| -- | ---- | ---- | ---- |
| 后端单元测试 `backend/tests/unit/` | pytest + pytest-asyncio（`asyncio_mode = "auto"`） | 领域纯逻辑（状态机、证件号/密码/文件规则）；服务层用例（仓储与 Storage 用 `tests/fakes.py` 的 Fake 替身，不连 DB/MinIO） | 无外部依赖 |
| 后端集成测试 `backend/tests/integration/` | pytest + httpx `AsyncClient(transport=ASGITransport(app))` + 真实 MySQL 测试库 | 仓储 SQL、HTTP 接口全链路、并发状态流转、导出文件内容 | 需 `docker compose up -d`（MySQL 测试库 `insurance_archive_test`） |
| 基础设施契约测试 | pytest（标记在 integration 目录） | `MinioStorage` 对真实 MinIO 测试桶 `insurance-archive-test` 的 put/get/remove；`EasyOfdConverter` 对 `tests/fixtures/sample.ofd` 的真实转换 | MinIO 容器 + 样例 OFD |
| 前端单元/组件测试 | Vitest + @vue/test-utils + jsdom | utils、auth store、路由守卫、通用组件、前端校验纯函数（见 8.7） | 无 |
| 端到端手工验证 | 浏览器工具 | 登录→登记→上传→检索→状态流转→统计→角色权限主流程（DoD 阶段执行并记录） | 全栈启动 |

- 测试隔离：集成测试会话开始时在测试库上执行 `alembic upgrade head`；每个用例前 `SET FOREIGN_KEY_CHECKS=0` 后 TRUNCATE 全部业务表再恢复；测试使用的 MinIO 桶、数据库均与开发库分离。
- 测试注入：接口集成测试通过 FastAPI `dependency_overrides` 注入 `FakeStorage`（内存字典）与 `FakeOfdConverter`（返回固定最小 PDF 字节），保证确定性；真实 MinIO / 真实 easyofd 各由独立契约测试覆盖。
- 测试样本文件在测试代码内动态生成：最小合法 PDF（`%PDF-1.4\n...%%EOF`）、1×1 PNG 字节、仅含 `OFD.xml` 的最小 ZIP（OFD 魔数校验用）、伪造扩展名文件（如 `.pdf` 实为 PNG 字节）、超限字节流（生成器流式产生，不在磁盘落地大文件）。真实转换样例 `backend/tests/fixtures/sample.ofd` 在 T14 准备（需可被 easyofd 解析；无法取得时停下汇报，不得静默跳过）。

### 9.2 单元测试用例清单（关键用例）

| 模块 | 关键用例 |
| ---- | -------- |
| `domain/status_machine` | 4 状态 × 6 action 全部合法流转；`voided` 终态拒绝任何 action；不满足 from 状态的组合全部抛 `ARCHIVE_INVALID_TRANSITION`；`REASON_REQUIRED` 恰为 `return_correction`、`return_to_pending`、`void` |
| `domain/identity` | 4 类证件号规范化（去空白、大小写）与正则；脱敏：长度 8/9/12 边界、短证件全掩码；密码策略（过短、纯数字、纯字母、无特殊限制、64 位上限）；证件号 HMAC 确定性、不同输入不碰撞 |
| `domain/file_rules` + validator | 扩展名白名单（含大小写、无扩展名）；声明 MIME 不匹配拒绝；PDF/PNG/JPG 魔数匹配与伪造拒绝；OFD 需 ZIP 且根含 `OFD.xml`（无 OFD.xml 的普通 zip 拒绝）；空文件；流式超限中止（≤20MB 通过，超 1 字节拒绝）；文件名清洗（`../../a.pdf`、`C:\x\b.ofd`、控制字符、超长截断、空名回退）；OFD 缓存键 = `previews/{sha256}.pdf` |
| `core/security` | bcrypt 哈希与校验（错误密码失败）；JWT 有效/过期/篡改签名/错误算法区分；Fernet 往返与篡改失败；`require_permission`：401、423 门禁允许列表、403、any_of、admin 恒通过、权限即时变化 |
| `services/auth_service` | 登录成功签发；密码错误与用户不存在同一错误码；密码正确但 pending/disabled 分别返回 `USER_PENDING`/`USER_DISABLED`；注册重复用户名；改密校验旧密码、新旧不同、清除 `must_change_password`；`register/login/password_change` 审计调用（断言审计参数而非调用次数） |
| `services/user_service` + `role_service` | 创建用户强制改密标记；不能停用自己；移除/停用最后一个启用 admin 被拒；approve 仅限 pending 且角色非空；reset 置强制改密；admin 角色修改被拒；角色权限全量替换且审计记录 added/removed |
| `services/policy_service` | 客户复用不覆盖既有姓名/电话；新客户写入密文/摘要/脱敏列（断言入库值无明文）；保单编号重复；终止日 < 生效日拒绝；停用险种拒绝；存在已归档档案时 PATCH 返回 `POLICY_LOCKED_BY_ARCHIVED` |
| `services/archive_service`（上传/编辑/删除/状态） | metadata 与文件数量不等拒绝；第 N 个文件非法时前面已上传对象全部被补偿删除（FakeStorage 剩余对象为空）；DB 失败补偿；编辑仅限待归档/待补正；删除仅限待归档/待补正且对象删除失败不阻断 DB 删除并记录；状态变化 `archived_at` 置位/清空规则；原因空白视为未填；状态日志内容正确 |
| `services/file_access_service` | PDF/图片预览元数据；OFD 首次转换写缓存键、二次命中缓存不调用转换器；转换异常/非 PDF 输出 → `OFD_PREVIEW_FAILED` 且不写缓存；下载文件名 RFC 5987 |
| `services/stats_service` + `export/excel` | 四类统计结果与筛选透传；缺失月份补 0；导出超 10000 行拒绝；Excel 列头、脱敏证件号（无明文/密文/摘要）、时间 UTC+8、公式注入前缀 `'` |
| `domain/filters` | 各参数解析与默认值；日期边界 00:00:00/23:59:59；非法 status/sort_by 拒绝；LIKE 通配符转义 |

覆盖率门禁：`app/domain` + `app/services` 行覆盖率 ≥ 80%（`cd backend && uv run pytest --cov=app.domain --cov=app.services --cov-fail-under=80`）。

### 9.3 集成测试场景（HTTP 全链路）

1. **认证与 RBAC**：注册 → 待审核登录 403 → 管理员 `approve` → 登录成功且 `must_change_password=true` → 未改密访问业务接口 423 → 改密后正常访问 → `me` 菜单与权限点正确；管理员停用某业务用户后，该用户旧 JWT 下一请求 403 `USER_DISABLED`；修改角色权限点后（如客服角色加上 `stats:view`）下一次请求权限立即变化。
2. **业务登记与检索**：业务人员登记保单（内联新客户 + 已有客户复用）→ 上传 PDF/PNG/OFD → 全部为待归档 → 用 `GET /archives` 覆盖 5.4 全部条件组合（含模糊保单号、姓名、完整证件号摘要命中、状态多选、登记时间范围、排序、分页）→ 详情返回脱敏证件号且响应文本不含完整证件号/摘要/密文。
3. **文件规则与错误**：伪造扩展名、超 20MB、空文件、OFD 为普通 zip、`metadata` 数量不匹配分别返回对应错误码，且 MinIO 测试替身/FakeStorage 中无残留对象。
4. **状态维护**：待归档→（缺原因退回补正 422）→带原因待补正→补正提交→待归档→归档确认（`archived_at` 非空）→已归档编辑/删除被拒→退回待归档（`archived_at` 清空）→再归档→作废→终态再流转 409；非法流转 409；状态历史完整。
5. **并发流转**：`asyncio.gather` 对同一档案同时发两个合法 `archive`（或一个 `archive` 一个 `void`）请求，恰好一个成功，另一个 409，状态日志仅 1 条成功记录。
6. **文件访问**：下载字节 SHA-256 与上传一致；PDF 预览 `Content-Type: application/pdf` 与 `nosniff` 头；无 `file:preview` 权限用户 403；OFD 预览两次请求第二次不调用 Fake 转换器（断言缓存键）；转换失败返回 `OFD_PREVIEW_FAILED`；审计表出现 `file_preview`/`file_download`。
7. **统计与导出**：构造跨状态、跨险种、跨月份、跨登记人的数据集 → `dashboard` 四组数据与手算一致、缺失月份为 0 → 导出 xlsx 可被 openpyxl 读回，校验列头、行数、脱敏值、公式前缀；业务人员有 `stats:export`、客服无 `stats:view` 被 403。
8. **用户/角色/审计**：管理员创建用户、审核、重置密码、调整角色权限；`GET /audit-logs` 按用户名/动作/资源类型/时间范围筛选能查到对应记录；审计 detail 不含密码/证件号/Token。

### 9.4 质量门禁命令（仓库根目录执行）

```bash
docker compose up -d
cd backend && uv run alembic upgrade head
cd backend && uv run pytest tests/unit -v
cd backend && uv run pytest tests/integration -v
cd backend && uv run pytest --cov=app.domain --cov=app.services --cov-fail-under=80 --cov-report=term-missing
cd backend && uv run ruff check . && uv run mypy app
cd frontend && npm test -- --run
cd frontend && npm run lint && npm run build
```

（`cd` 命令在仓库根目录按 0 节配置执行时等价使用 `cd backend && ...` / `cd frontend && ...`；结果必须真实引用输出。）

## 10. 安全评估

### 10.1 敏感面清单

认证/会话、RBAC 权限、用户输入与查询、文件上传/下载/预览、敏感数据（客户证件号）、密钥/配置、路径处理、管理后台接口、对象存储访问、导出数据。无支付、无外部 LLM 调用。

### 10.2 控制措施（对照 `.claude/rules/04-security.md` 与 CLAUDE.md 第 8 节）

| 风险 | 控制措施 | 验证方式 |
| ---- | -------- | -------- |
| 密码泄露 | bcrypt（因子 12）哈希存储，接口与日志永不返回/记录密码；密码策略 8~64 含字母数字；bcrypt 超长截断防护（≤64 字符） | 单测 + 审计/日志检查 |
| 凭证/密钥硬编码 | `.env` 不入库并列入 `.gitignore`，提供 `.env.example` 占位值；`Settings` 必填密钥无默认值启动即失败；日志脱敏清单 | `test_config.py` + 代码审查 |
| JWT 风险 | HS256，密钥 ≥32 字节；有效期 480 分钟；每请求查库校验用户状态、重新加载权限（停用/权限变更即时生效）；过期/无效区分；登录失败统一提示防用户名枚举 | 集成测试场景 1 |
| 越权/IDOR | 所有业务路由声明权限点，`require_permission` 统一校验；用户状态每次查库；前端 `v-perm` 仅体验优化，不承担安全；按 ID 访问的档案/保单接口同样校验权限点 | 权限矩阵集成测试 |
| 文件上传 | 扩展名白名单 + 声明 MIME 校验 + 魔数/内容校验（OFD 校验 zip 根 `OFD.xml`）；流式计数防超限；单批 ≤10 个；文件名清洗与截断；对象键 UUID 不含原文件名（防路径遍历/覆盖）；禁止 SVG/HTML 等可主动执行内容 | 单测 + 集成场景 3 |
| 文件访问 | 所有预览/下载经后端鉴权并记录审计；MinIO 桶私有（不配置匿名读策略），不向前端分发预签名 URL 或 MinIO 地址；响应 `X-Content-Type-Options: nosniff`、`Cache-Control: no-store, private`；仅白名单 MIME 内联 | 集成场景 6 |
| 注入 | 全部查询使用 SQLAlchemy 参数绑定，禁止拼接 SQL；LIKE 查询转义 `%`/`_`；Excel 导出对 `= + - @` 开头的文本前置 `'` 防公式注入；前端不使用 `v-html` | 单测 + 代码审查 |
| 敏感数据 | 证件号 Fernet 加密入库 + HMAC-SHA256 摘要列精确检索 + 脱敏列展示；接口、审计、日志、Excel 均只出现脱敏值；密钥/摘要密钥仅环境变量 | 集成场景 2、7 + 单测断言响应/入库值无明文 |
| CORS/跨域 | `CORS_ORIGINS` 显式白名单，不使用 `*` 搭配凭证 | 代码审查 |
| 错误信息泄露 | 统一错误体 `{code, message, request_id}`；未知异常仅返回 `INTERNAL_ERROR`，堆栈只进文件日志 | `test_exceptions.py` |
| 审计 | 登录、权限/角色变更、上传/下载/预览/删除、状态变更、导出写入 `audit_logs`，成功操作同事务原子写入；detail 白名单键，禁止敏感字段 | 集成测试 + 审计查询 |
| 依赖安全 | T1 安装时用 `uv`/`npm` 锁版本；核查许可证（重点含 easyofd 及其传递依赖 PyMuPDF 等）；运行 `pip-audit`/`npm audit`（如可用）并记录结果到 `log.md`；发现高危漏洞升级或替换 | T1 验收记录 |
| 隐私 | 测试数据、示例数据全部虚构；测试库/桶与开发隔离；日志、审计、测试夹具无真实用户数据 | 代码审查 |

### 10.3 验收前安全复查

全部任务完成后，按 CLAUDE.md 第 8 节检查项逐条复查并由独立只读审查（两阶段审查）确认；未通过不验收。

## 11. 性能预算、并发与风险

### 11.1 性能与资源预算（单机演示规模）

| 项 | 预算/设计 |
| -- | --------- |
| 上传 | 单文件流式读 1MB 块写临时文件并算 SHA-256，内存不随文件大小增长；单批最多 10 文件 × 20MB（临时磁盘峰值 ≤200MB，处理完即清理）；串行上传 |
| 预览/下载 | 64KB 分块流式输出；不在内存整文件缓存 |
| OFD 转换 | 线程池执行 + `asyncio.Semaphore(2)` 限流（防 PyMuPDF 多并发内存峰值）；按 `sha256` 缓存，重复预览不重复转换；记录耗时日志 |
| 导出 | 最多 10000 行，openpyxl 内存构建 Workbook（线程池），约数十 MB 量级可接受；超出拒绝 |
| 查询 | 列表分页 `page_size ≤ 100`；索引覆盖 4.2 设计的条件列；统计为简单聚合 + 索引列分组，演示数据规模（≤1 万档案）毫秒~百毫秒级 |
| 超时 | 前端 Axios 默认 15s，上传/预览/导出 60s；后端数据库连接 `pool_pre_ping=True`、`pool_recycle=1800` |
| 运行 | 后端单 uvicorn worker（信号量为进程内）；演示环境不设高并发目标 |

### 11.2 风险与应对

| 风险 | 影响 | 应对 |
| ---- | ---- | ---- |
| `easyofd` 对复杂版式 OFD 转换失败/失真/API 与预期不符 | OFD 在线预览不可用 | 转换器隔离在 `infrastructure/ofd/converter.py`；失败不缓存并返回 `OFD_PREVIEW_FAILED` 降级下载；T14 用真实样例验证，不可用则停下汇报更换方案 |
| 依赖许可证/维护风险（easyofd 及其传递依赖如 PyMuPDF、reportlab 等） | 合规与可用性 | T1 安装时核查许可证与漏洞并记录；仅校内演示不对外分发 |
| MinIO 对象删除失败产生孤儿对象 | 存储泄漏 | D13：DB 删除优先，对象删除失败记 ERROR 日志 + 审计 `storage_cleanup_failed`，可按审计清理 |
| DB 提交失败时 MinIO 已上传对象 | 孤儿对象 | D13 补偿删除；上传服务单测覆盖（T13） |
| 状态并发修改 | 状态错乱/重复日志 | `SELECT ... FOR UPDATE` 行锁 + 事务内状态机校验；集成并发测试（场景 5） |
| JWT 无法即时吊销（改密后旧 token 最长 480 分钟内仍有效，停用即时生效） | 低（演示规模） | 已记录为约定；每请求校验用户状态；如需加强可后续加 token 版本号 |
| 时间时区不一致 | 统计/筛选偏差 | DB 存 UTC、接口 ISO 8601、前端本地展示、导出 UTC+8；日期边界单测 |
| 环境差异（Python 3.13 损坏、容器未启动） | 启动失败 | 用 `uv` 托管 Python 3.12；启动步骤写入 README；后端启动检查 DB/MinIO 失败给出明确日志 |
| 大数据量下 LIKE `%kw%` 不走索引 | 查询变慢 | 演示规模可接受；已对保单编号精确模式使用索引、模糊为包含匹配，论文中说明 |

## 12. 部署、运维与回滚

### 12.1 启动与停止（开发/答辩环境）

1. `docker compose up -d`：启动 MySQL 8.0（含健康检查、持久化卷）与 MinIO（9000/9001），`minio-init` 一次性服务创建桶 `insurance-archive` 后退出。
2. 后端（首次）：`cd backend && uv sync` → `uv run alembic upgrade head` → `uv run python -m app.seed` → `uv run uvicorn app.main:app --reload --port 8000`。
3. 前端：`cd frontend && npm install && npm run dev`（5173，代理 `/api` 到 8000）。
4. 停止：前端/后端 Ctrl+C；`docker compose down`（保留数据卷）；`docker compose down -v` 仅用于清库重置。
5. 生产式演示：前端 `npm run build` 产出 `dist/`；后端 `uv run uvicorn app.main:app --host 0.0.0.0 --port 8000`（单 worker，见 11.1）。

### 12.2 回滚与兼容

- 代码回滚：每个任务单独提交（用户要求时），出问题按任务 `git revert` 对应提交。
- 数据库回滚：每个 Alembic 版本实现 `downgrade()`；本次为全新项目无存量数据，回滚路径为 `uv run alembic downgrade -1`（破坏性，仅开发期）或 `docker compose down -v` 重建；若后续有演示数据，迁移前备份：`mysqldump` + `mc mirror` 导出桶对象。
- 对象存储与 DB 无跨系统事务：按 D13 补偿与审计留痕，回滚代码不改变已存对象结构（对象键仅用 UUID/hash 与日期前缀）。
- 配置回滚：环境变量集中在 `.env`，schema 不变（3.3 全量列出），文档同步于 `.env.example` 与 README。

### 12.3 文档同步

T26 产出 `README.md`：项目结构、环境准备、启动/停止/重置步骤、默认管理员说明（不写真实密码）、测试与门禁命令、常见问题（Python 版本、Docker 未启动、端口占用）。接口文档以 FastAPI `/docs` 为准。

## 13. 第 4 段新增约定（请确认）

1. 集成测试使用同 MySQL 容器内的独立测试库 `insurance_archive_test`；接口集成测试注入 `FakeStorage`/`FakeOfdConverter` 保证确定性，MinIO 适配器与真实 easyofd 转换各由独立契约测试（真实测试桶 `insurance-archive-test`、`tests/fixtures/sample.ofd`）覆盖。
2. 覆盖率门禁范围为 `app/domain` + `app/services` 行覆盖率 ≥ 80%。
3. 运行环境单 uvicorn worker（OFD 信号量为进程内）；多 worker 部署与外部限流不在范围内。
4. 依赖许可证与漏洞核查在 T1 完成并记入 `log.md`（重点核查 easyofd 及其传递依赖）。
5. 每个任务在用户明确要求提交时才提交，默认不主动 commit/push。
6. 前端 E2E 不做自动化，DoD 阶段用浏览器工具人工验证主流程并在汇报中记录；无浏览器工具时给出人工验证步骤。
7. 真实 OFD 样例若在 T14 无法获得可被 easyofd 解析的文件，停下向用户汇报，不静默跳过或弱化测试。

