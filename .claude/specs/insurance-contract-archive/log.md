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

## T4 统一异常处理、日志与 request_id 中间件

- 中间件用纯 ASGI 实现（非 `BaseHTTPMiddleware`），避免后续文件流式下载/预览被缓冲；`add_middleware` 顺序为 AccessLog（先）→ RequestId → CORS（最后，最外层），在 `main.py` 注释说明。
- 错误响应统一 `{code, message, request_id[, errors]}` 并带 `X-Request-Id` 响应头；`InfrastructureError` 的内部 detail 只进日志，响应固定为通用 500 `INTERNAL_ERROR`。
- 未预期异常由 Starlette `ServerErrorMiddleware` 在外层兜底：异常离开 RequestId 中间件后 contextvar 已重置，处理器改为从 `request.state.request_id` 取 request_id 并显式 `bind(request_id=...)` 写日志。
- 测试通用 500 处理器时 httpx `ASGITransport(raise_app_exceptions=False)`，否则 Starlette 发送 500 响应后会继续抛出原异常。
- loguru patcher 初次实现时 `logger.configure(extra={"request_id": "-"})` 使 extra 的默认值恒为真，覆盖了 contextvar 注入；改为不设默认 extra，由 patcher 统一补 `request_id = contextvar 或 "-"`，并递归脱敏 extra 中的 password/secret/token/authorization/id_number 键。
- `logger.configure(patcher=...)` 的 mypy 类型为 `Callable[[Record], None]`，patcher 参数用 `Any` 消除类型不兼容。
- 访问日志只记录 `method/path/status/duration_ms/user_id/request_id`，不记录请求体与查询串；`user_id` 由认证依赖后续写入 `request.state.user_id`，中间件读取 scope state。
- 测试中 `X-Request-Id` 非法值用例不能用中文（HTTP 头仅 ASCII），改为 ASCII 非法字符。
- 验收：`pytest tests/unit -q` 140 passed、`pytest tests/ -q` 146 passed；`ruff`、`mypy app`（18 files）通过；uvicorn 实测 `/health` 200，未知路径返回 404 统一体且回显 `X-Request-Id: smoke-404`，`backend/logs/app.log` 记录两条访问日志（含 request_id、耗时）。

## T5 领域实体、仓储接口与用户/RBAC 仓储实现

- 新增 `domain/entities.py`（不可变 `frozen dataclass` 实体 + `Page[T]`，状态/类别字段全部用领域枚举）、`domain/repositories.py`（全部仓储 `Protocol`，异步方法，不暴露框架类型；仓储不 commit，事务归应用层）。
- 新增基础设施仓储：`infrastructure/db/repositories/user_repo.py`（`SqlAlchemyUserRepository`）、`role_repo.py`（`SqlAlchemyRoleRepository`、`SqlAlchemyPermissionRepository`）。
- 实体/仓储约定：查询不到返回 `None`；`update(entity)` 对不存在记录抛 `DomainError(NOT_FOUND)`；创建时 flush 取 id；用户/角色/权限状态列经 `.value` 落库、读取转回枚举。
- `get_permission_codes_for_user` 特殊规则：用户拥有 `admin` 角色时直接返回 permission 表全部权限点（即使 role_permissions 未全挂）；多角色时 `SELECT DISTINCT` 取并集。
- LIKE 查询统一转义 `\`、`%`、`_` 并指定 `escape="\\"`（用户列表按用户名/姓名搜索已覆盖通配符字面量用例）。
- 时间精度坑：MySQL `DATETIME`（默认 fsp=0）读写会截断微秒，导致 `create()` 返回实体与再查询实体 `created_at` 不等；`utcnow()` 改为截断到秒（`microsecond=0`），全库时间统一秒级。
- 业务仓储协议（`CustomerRepository`/`InsuranceProductRepository`/`PolicyRepository`/`ArchiveRepository`/`StatusLogRepository`/`AuditRepository`）本任务只定义接口，实现分别在 T7/T10 补齐。
- 验收：`pytest tests/integration/test_user_rbac_repos.py -q` 9 passed（用户 CRUD/分页/通配符转义、角色替换与查询、未知角色 FK 冲突、多角色权限并集、admin 恒全权限、角色权限全量替换去重、活跃管理员计数）；`pytest tests/ -q` 155 passed；`ruff`、`mypy app`（23 files）通过。

## T6 安全工具与认证依赖

- 新增 `app/core/security.py`：`hash_password`/`verify_password`（bcrypt 因子 12，经 `anyio.to_thread.run_sync` 进线程池；非法哈希返回 False）、`create_access_token`/`decode_access_token`（HS256，`{sub: str(user_id), iat, exp, jti}`，`require` 四声明；过期 → `AUTH_TOKEN_EXPIRED`，其它无效 → `AUTH_TOKEN_INVALID`）、`FernetCipher`（解密失败抛 `InfrastructureError`）、`IdNumberHasher`（HMAC-SHA256 hex）。
- 新增 `app/core/deps.py`：`Actor`（含 `roles`、`permissions`、`role_codes`、`has_permission`（admin 角色恒通过）、`has_any_permission`）、`get_db`（`finally` 中 rollback）、`get_current_user`（HTTPBearer 解析，每次请求查库校验用户状态并加载角色/权限，写 `request.state.user_id` 供访问日志）、`require_permission(*codes, any_of=False)`（先强制改密 423 门禁，再 403 权限判定，白名单 `/api/v1/auth/me`、`/api/v1/auth/password`、`/api/v1/auth/login`）。
- ruff 的 B008 规则禁止参数默认值中调用 `Depends(...)`/函数：按 FastAPI 推荐改用 `Annotated[T, Depends(...)]` 类型别名（测试中定义模块级别名），未全局忽略规则。
- 测试中 HS512 算法拒绝用例使用 64 字节密钥避免 PyJWT `InsecureKeyLengthWarning`；纯文本字面量 `.encode("utf-8")` 按 ruff UP012 改为 bytes 字面量。
- 验收：`pytest tests/unit/test_security.py tests/unit/test_deps_permissions.py -q` 30 passed（bcrypt 往返/非法哈希、JWT 往返/唯一 jti/过期/换密钥/畸形/缺声明/非整数 sub/错误算法、Fernet 往返随机密文/篡改/换密钥、HMAC 确定性与长度；Actor 权限、200/403、admin 绕过、any_of、all、423 门禁、白名单、改密后放行、缺/错 Authorization→401、get_db 不连库）；`pytest tests/ -q` 185 passed；`ruff`、`mypy app`（25 files）通过。

## T7 认证用例与接口（注册/登录/me/改密）+ 审计写入

- 新增 `schemas/common.py`（`ok(data)` 统一成功体 `{"code":"OK","message":"ok","data":...}`）、`schemas/auth.py`（注册/登录/改密请求与响应模型；password 长度策略交给领域层给中文提示，Pydantic 只做 max_length=128 防护）、`services/auth_service.py`（`register_user`、`login`、`get_me`、`change_password`、`build_menus`、`UserProfile`/`LoginResult`）、`api/v1/auth.py`、`api/v1/router.py`、`infrastructure/db/repositories/audit_repo.py`（`record` + `list_paged`），并在 `main.py` 挂载 `/api/v1` 路由。
- 认证服务细节：注册预查用户名 + `begin_nested()` 保存点捕获 `IntegrityError` 转 `USERNAME_EXISTS`；登录用户名不存在时也执行一次 `hash_password` 做时序缓解，密码错误/不存在/待审核/停用均写 `login_failure` 审计并单独提交；密码校验通过后才判断 pending/disabled；成功写 `login_success` 审计；改密校验原密码、新旧不同、密码策略后更新哈希并清 `must_change_password`，写 `password_change` 审计。
- `Actor` 增加 `phone` 字段（默认 None），`get_current_user` 带入，用于 `/auth/me` 返回。
- 会话引擎改为按配置懒加载（`get_engine`/`get_sessionmaker`/`dispose_engine`）；原因：`pytest tests/` 采集顺序中 `integration` 先于 `unit` 或反之都会触发 `get_settings` 缓存与模块级引擎提前固定连接串；集成 conftest 覆盖 `DATABASE_URL` 后调用 `get_settings.cache_clear()`，并新增 autouse fixture 在每个用例后 `dispose_engine()`，避免 asyncmy 连接跨事件循环复用。
- 服务层依赖注入约定：路由构造对应仓储传入服务函数（服务函数签名为 `session + 具名仓储参数`），单元测试用 `tests/fakes.py`（`FakeSession`、`InMemoryUserRepository`、`InMemoryRoleRepository`、`InMemoryPermissionRepository`、`InMemoryAuditRepository`）替换，不触达真实 IO。
- ORM 模型类名为 `User`（非 `UserModel`），测试导入时用 `from ...models import User as UserModel` 别名。
- 验收：`tests/unit/test_auth_service.py` 24 passed（注册成功/重复/唯一冲突保存点/7 组校验错误、登录成功 token 与菜单、错密码/未知用户/待审核/停用失败审计、强制改密标记、get_me 与 admin 全菜单、build_menus 过滤、改密成功与 4 组校验错误）；`tests/integration/test_auth_api.py` 7 passed（注册 201 入库与审计、空手机号归一、重复用户名 409/校验 400、待审核→激活完整登录生命周期与权限/菜单、me 与 401/403 停用即时失效、改密全流程、admin 全菜单）；`pytest tests/ -q` 216 passed；`ruff`、`mypy app`（35 files）通过。

## T8 种子脚本

- 新增 `app/seed.py`：`seed_all(session_factory, settings) -> SeedReport`、`python -m app.seed` 入口；预置 13 个权限点、4 个角色（业务 9 权限 / 理赔 3 / 客服 3 / 管理员全部）、示例 5 个险种（TERM_LIFE 定期寿险、CRITICAL_ILLNESS 重疾险、MEDICAL 医疗险、ACCIDENT 意外险、PROPERTY 企业财产险）。
- 幂等实现：权限点按 code 缺失插入、已存在同步 name/module/type/sort_order（不删额外权限点）；角色仅缺失插入（`is_builtin=True`）；非管理员角色**仅新建时**写入预置权限点，重跑不覆盖管理员界面修改；管理员角色每次同步为全部权限点（含额外自定义权限点，缺失补、多余删）；默认管理员仅当系统无任何用户且该用户名不存在时创建，密码经领域策略校验，创建后 `must_change_password=True`；示例险种仅表为空时写入。
- 事务：整个 seed 在一个事务内，失败（如管理员初始密码不合规抛 `DomainError`）整体回滚，不留下半初始化数据；输出仅打印数量摘要，不打印密码/哈希。
- 权限点 `module` 取值：`归档业务` / `统计` / `系统管理`；`sort_order` 在模块内从 1 递增。
- 验收：`tests/integration/test_seed.py` 7 passed（首次初始化全量断言含 bcrypt 校验与输出无密码、二次运行幂等计数不变、重跑保留业务角色自定义权限/险种停用/管理员已改密状态并同步被改名权限点与新增自定义权限点、管理员权限缺失自动补回、已有普通用户或同名用户时不创建默认管理员、弱初始密码整体回滚）；`pytest tests/ -q` 223 passed；`ruff`、`mypy app`（36 files）通过；开发库 `insurance_archive` 已迁移并实测 `python -m app.seed` 首次输出（13 权限/4 角色/15 预置权限/管理员已创建/5 险种）与二次运行全部跳过。

## T9 用户管理与角色权限配置接口

- 新增 `schemas/user.py`（`CreateUserRequest`/`UpdateUserRequest`/`ApproveUserRequest`/`ResetPasswordRequest`/`UserOut`/`UserListOut`/`RoleBriefOut`）、`schemas/role.py`（`RoleOut`/`PermissionOut`/`UpdateRolePermissionsRequest`）、`schemas/common.py` 增加 `iso_utc(dt)`（UTC naive → 带 `Z` 的 ISO 8601）。
- 新增 `services/user_service.py`（`list_users`、`get_user_detail`、`create_user`、`update_user`、`approve_user`、`reset_password`、`UserUpdate`/`UserWithRoles`）与 `services/role_service.py`（`list_roles`、`list_permissions`、`set_role_permissions`、`RoleWithCodes`）；新增 `api/v1/users.py`、`roles.py`、`permissions.py` 并在 `router.py` 注册。
- 业务规则：创建用户 `active + must_change_password=True`、角色须全部有效；`PUT /users/{id}` 用 `payload.model_fields_set` 区分字段未传与传空（`phone: ""` 归一为清空、`role_ids: []` 清空角色；启用状态无角色报 `VALIDATION_ERROR`）；不能停用自己 `CANNOT_DISABLE_SELF`；目标原为启用管理员且变更后不再是且 `count_active_admins() <= 1` 报 `LAST_ADMIN_PROTECTED`；审核仅 `pending` 否则 `USER_NOT_PENDING`；重置密码走密码策略并强制改密。角色列表对 admin 展示全部权限点；配置角色权限时 admin 报 `ADMIN_ROLE_IMMUTABLE`、无效权限点 `VALIDATION_ERROR`、审计 detail 记录 `added`/`removed` 权限点 code。
- 测试坑：新建用户/重置密码后 `must_change_password=True`，访问业务接口会先被 423 门禁拦截而不是 403；集成测试中验证「缺权限 403」前需先把测试用户的 `must_change_password` 置为 False。
- ruff B008 对 query 参数默认值 `Query(...)` 告警：改用 `Annotated[T, Query(...)] = default` 写法。
- 验收：`tests/unit/test_user_rules.py` 18 passed（创建成功/重复/5 组校验、更新资料与清空电话、启用必须有角色/停用可清空、无效角色与不存在用户、不能停用自己、最后管理员保护与双管理员放行、审核规则、重置密码规则、列表分页筛选与详情、角色列表 admin 全权限展示、角色权限替换与审计 added/removed、admin 不可改/无效权限/不存在角色）；`tests/integration/test_user_role_api.py` 7 passed（列表分页/筛选/脱敏/401/403/400、创建用户全流程与改密、审核流程、更新规则含 409/400/404、重置密码、角色权限配置且权限变更对已登录用户下一请求即时生效、审计留痕无密码）；`pytest tests/ -q` 248 passed；`ruff`、`mypy app`（43 files）通过。

## T10 业务仓储与存储接口

- 新增 `domain/storage.py`：`Storage` Protocol（`upload_file`、`download_to_file`、`iter_chunks(object_key, chunk_size=65536)`、`remove_object`、`object_exists`）；实现失败统一抛 `InfrastructureError`（T12 由 `MinioStorage` 实现，测试用 `FakeStorage`）。
- 新增基础设施仓储实现：`customer_repo.py`（`SqlAlchemyCustomerRepository`：`get_by_id`/`find_by_identity`/`create`/`search`，姓名 LIKE 转义 `%` `_`）、`product_repo.py`（`list(include_disabled)`/`get_by_id`/`get_by_code`/`get_by_name`/`create`/`update`）、`policy_repo.py`（`get_by_id`/`get_by_number`/`create`/`update`，`update` 不改保单编号）、`archive_repo.py`（`get_by_id`/`get_for_update`（`with_for_update()` 行锁）/`list_by_policy` 登记时间倒序/`create`/`update`/`delete`/`exists_archived_for_policy`）、`status_log_repo.py`（`create`/`list_by_archive` 最新在前/`delete_by_archive`）。
- `tests/fakes.py` 扩展：`FakeStorage`（内存对象存储，`fail_upload_on_call`/`fail_remove` 可注入失败，记录 `upload_calls`/`removed_keys`）以及 `InMemoryCustomerRepository`、`InMemoryInsuranceProductRepository`、`InMemoryPolicyRepository`、`InMemoryArchiveRepository`、`InMemoryStatusLogRepository`，供后续 T11/T13/T15 单元测试复用。
- MySQL 8 的 CHECK 约束（`ck_policies_expiry_after_effective`）违反时抛 `OperationalError(3819)` 而非 `IntegrityError`：仓储集成测试按 `OperationalError` 断言；业务服务层仍须先做日期校验返回 `VALIDATION_ERROR`。
- 行锁测试：两独立会话，会话 A `get_for_update` 持锁期间会话 B 的同方法任务保持阻塞，A commit 后 B 在 5s 内返回（`sleep(0.3)` 仅用于观察阻塞，不是掩盖竞态）；SQLAlchemy 条件列表需标注 `list[ColumnElement[bool]]` 以通过 mypy。
- 验收：`tests/integration/test_business_repos.py` 7 passed（客户创建/按 `(id_type, id_number_hash)` 查找/姓名与通配符字面量搜索；险种 CRUD 与启停过滤、重复编码冲突；保单 CRUD、编号不可变、重复编号与日期 CHECK 约束；档案 CRUD/列表倒序/已归档判定/更新/删除/对象键唯一冲突；`SELECT ... FOR UPDATE` 行锁阻塞与释放；状态日志创建/倒序查询/按档案删除/外键冲突）；`pytest tests/ -q` 255 passed；`ruff`、`mypy app`（49 files）通过。

## T11 险种字典、客户搜索与保单登记/查询/修改

- 新增 schemas：`product.py`（`ProductOut`/`CreateProductRequest`/`UpdateProductRequest`/`SetProductStatusRequest`）、`customer.py`（`CustomerOut` 仅脱敏字段）、`policy.py`（`ExistingCustomerRef` 与 `NewCustomerRef` 均 `extra="forbid"`，联合类型 `CustomerRef`；`RegisterPolicyRequest`/`UpdatePolicyRequest`/`PolicyOut` 及嵌套 `PolicyProductBrief`/`CustomerBrief`/`ArchiveBrief`）。
- 新增 services：`product_service.py`（`list_products`、`create_product`、`update_product`、`set_product_status`；编码 `^[A-Za-z0-9_]{2,50}$`、名称 1~100；编码/名称重复 409 `DUPLICATE_RESOURCE`）；`customer_service.py`（`search_customers`：`keyword` 与 `id_number+id_type` 至少一项，否则 400 字段 `keyword`/`id_type`；`find_or_create_customer`：规范化→`(id_type, hash)` 查重复用，不覆盖既有姓名/电话；新建时 Fernet 加密 + HMAC 摘要 + 脱敏列，唯一冲突保存点回滚后回查复用）；`policy_service.py`（`register_policy`、`lookup_policy`、`get_policy_detail`、`update_policy`、`CustomerInput`/`PolicyDetail`）。
- 新增 API：`api/v1/products.py`（`GET /products` 登录可用，`include_disabled=true` 需 `product:manage` 否则 403；写操作需 `product:manage`）、`customers.py`（`GET /customers/search` 需 `archive:create`，返回脱敏）、`policies.py`（`POST /policies/register` 201 需 `archive:create`；`GET /policies/lookup` 需 `archive:create`；`GET /policies/{id}` 需 `archive:view`；`PATCH /policies/{id}` 需 `archive:update`），`router.py` 注册；`_customer_brief` 直接使用 `domain.entities.Customer` 类型。
- 业务规则：保单编号 trim 后 `^[A-Za-z0-9_\-]{4,50}$`；`expiry_date >= effective_date` 预校验返回 400（不依赖 DB CHECK 抛 `OperationalError`）；险种不存在 404、已停用 400 字段 `product_id`；保单编号重复先预查再保存点兜底映射 `POLICY_NUMBER_EXISTS`，且预查在解析客户之前避免无谓新建客户；`PATCH` 保单前检查 `exists_archived_for_policy` → 409 `POLICY_LOCKED_BY_ARCHIVED`；原险种保持不变时即使已停用也允许改其他字段；审计 `policy_register`/`policy_update`（detail 仅 `policy_number`/`product_id`/`changed` 列表）与 `product_*`、客户信息不写明文证件号。
- 测试坑：pytest 辅助函数里 `policyholder or 默认值` 会把空 dict `{}` 误替换为默认客户，导致「非法空客户引用应 400」用例失准；改为 `is not None` 判断（属于测试代码问题，接口对 `{}` 与同时含 `customer_id`+客户字段的请求均返回 400 `VALIDATION_ERROR`）。
- 验收：`tests/unit/test_policy_service.py` 7 passed、`tests/unit/test_catalog_service.py` 5 passed（登记成功/内联新客户加密+脱敏+摘要+跨保单复用不覆盖、8 类校验错误、重复编号先查与保存点冲突、详情/编号定位、修改规则含停用险种/日期倒置/保单锁定；险种 CRUD 与重复/校验、客户搜索参数校验与摘要匹配、find-or-create 规则与冲突上抛）；`tests/integration/test_policy_api.py` 4 passed（险种 API 与权限/审计、客户搜索脱敏与 403、保单登记/复用客户/编号定位/详情/错误场景/DB 密文校验、保单修改规则与审计）；`pytest tests/ -q` 271 passed；`ruff`、`mypy app`（58 files）通过。

## T12 文件校验器与 MinIO 适配

- 新增 `infrastructure/files/validator.py`：`UploadLike` Protocol、`ValidatedFile`（含 `cleanup()`）、`sanitize_filename(filename, file_ext)`、`stream_to_temp_and_validate(upload, max_bytes, *, temp_dir=None, chunk_size=1MB)`。流程：先 `validate_declared_mime` 校验扩展名与声明 MIME（非法类型不落盘）→ `tempfile.mkstemp` 建临时文件 → 按块 `await upload.read` 流式写入（写入经 `anyio.to_thread.run_sync`）、边读边累计字节并更新 SHA-256，超 `max_bytes` 立即抛 `FILE_TOO_LARGE(413)` → 线程池调用 `detect_file_type` 做内容校验（PDF/PNG/JPG 魔数、OFD ZIP+根 `OFD.xml`、空文件）→ 返回 `ValidatedFile`；任何异常/取消（`BaseException`）都 unlink 临时文件。
- 文件名清洗：仅取最后一个 `/` 或 `\` 之后、去除控制字符（ord<32 或 127）、strip、截断 255 字符、空则回退 `unnamed.<ext>`。
- 新增 `infrastructure/storage/minio_storage.py`：`MinioStorage`（实现 `Storage` 端口）：`ensure_bucket` 幂等建桶；`upload_file`/`download_to_file`/`remove_object`/`object_exists`/`iter_chunks` 全部 SDK 调用经 `anyio.to_thread.run_sync`；`stat_object` 的 `S3Error` code 为 `NoSuchKey`/`NoSuchObject` 时返回 False，其余错误与 `MinioException`/`OSError` 统一包装为 `InfrastructureError`；`iter_chunks` 用 `try/finally` 关闭并 `release_conn`。
- MinIO 契约测试 `tests/integration/test_minio_storage.py`：从仓库根 `.env` 读取真实连接凭证（`MINIO_ENDPOINT`/`MINIO_ROOT_USER`/`MINIO_ROOT_PASSWORD`，不入库），使用独立测试桶 `insurance-archive-test`（由 `ensure_bucket()` 创建），对象 key 带 uuid 并在 finally 清理；缺 `.env` 时 `pytest.fail` 明确提示。
- 测试坑：Python 原始字符串 `r"...\x00..."` 是 4 个普通字符而非 NUL 控制字符，控制字符清洗用例需用普通字符串 `"\\...\x00..."`。
- 验收：`tests/unit/test_validator.py` 26 passed（PDF/PNG/JPG/OFD 成功校验与 SHA-256、3 字节分块读取内容与哈希一致、超限流式中止与临时文件清理、恰好上限通过、空文件、4 类伪造内容、4 类非法类型不落盘、流式路径文件名清洗与控制字符、8 组 `sanitize_filename`、255 截断）；`tests/integration/test_minio_storage.py` 4 passed（真实 MinIO 建桶幂等、上传/下载/分块读取/存在性/删除幂等、缺失对象抛 `InfrastructureError`、约 1MB 对象往返）；`pytest tests/ -q` 301 passed；`ruff`、`mypy app`（62 files）通过。

## T13 多文件上传流水线与接口

- 新增 `schemas/archive.py`（`UploadMetadata`：`contract_name` 1~200、`category: FileCategory`、`remark` ≤500；`ArchiveOut` 不含 `object_key`/`preview_object_key` 等内部存储键）、`services/archive_service.py`（`ArchiveUploadSpec`、`MAX_FILES_PER_UPLOAD=10`、`upload_archives`、`_compensate_storage`）。
- 新增 `api/v1/deps.py`：`get_storage(settings) -> Storage` 构造 `MinioStorage`，`StorageDep = Annotated[Storage, Depends(get_storage)]`；集成测试通过 `app.dependency_overrides[get_storage] = lambda: FakeStorage()` 注入内存存储。
- `api/v1/policies.py` 新增 `POST /api/v1/policies/{policy_id}/archives`（201，`archive:create`）：multipart 字段 `metadata`（JSON 字符串数组，`TypeAdapter(list[UploadMetadata])` 校验，JSON/校验失败统一 400 `VALIDATION_ERROR` 字段 `metadata`）+ 可重复 `files`；调用 `archive_service.upload_archives` 返回档案列表。
- 流水线（全成全败）：校验保单存在 → 校验数量（1~10 且与 metadata 相等）与元数据 → 全部文件 `stream_to_temp_and_validate`（任一失败整批拒绝、无任何对象上传）→ 依次 `storage.upload_file` 到 `contracts/{UTC yyyy}/{mm}/{uuid4().hex}` → 单事务插入 N 条档案（`pending_archive`）与 N 条 `archive_status_logs`（`register`，from NULL）及 N 条 `archive_upload` 审计（detail 含 `policy_id`/`archive_id`/`original_filename`/`file_size`/`sha256_prefix` 前 12 位）→ `session.commit()`；上传失败或 DB 写入/提交失败均逆序补偿删除本次已上传对象后重抛；`finally` 清理全部临时文件。
- `main.py` lifespan：启动时 `setup_logging` 后按配置构造 `MinioStorage` 并 `ensure_bucket()`，关闭时 `dispose_engine()`；实测 uvicorn 启动正常、`/health` 200。
- 踩坑：loguru 在 `except` 中使用 `.opt(exception=True)` 记录的是当前活动异常（上传失败），补偿删除失败应改为 `except Exception as exc: logger.opt(exception=exc)`；`FakeStorage.remove_object` 先记录 `removed_keys` 再按 `fail_remove` 抛错，便于断言「尝试删除但残留」；ORM 状态日志模型类名为 `ArchiveStatusLog`（测试导入需别名 `StatusLogModel`）；对象键前缀 `contracts/` 本身包含 `contract`，测试断言应检查完整文件名而非子串 `contract`。
- 验收：`tests/unit/test_upload_service.py` 14 passed（成功多类型入库+对象内容/状态日志/审计/临时清理、校验失败零上传、第 2 个上传失败补偿首个对象、DB 第 2 条失败补偿全部、commit 失败补偿、删除也失败不掩盖原始异常、7 组元数据/文件校验、超 10 个与保单不存在、OFD 与文件名清洗）；`tests/integration/test_upload_api.py` 3 passed（201 多文件上传与 DB 档案/状态日志/审计校验、保单详情含档案、9 类校验/400/422/413/404/403 错误且存储无残留、存储第 2 个失败返回 500 且补偿清理后重试成功）；`pytest tests/ -q` 318 passed；`ruff`、`mypy app`（65 files）通过。

## T14 预览、下载与 OFD 转换适配

- 新增 `domain/ofd.py`（`OfdConverter` Protocol 的 `async to_pdf(src_path) -> bytes`、`OfdConverterError`、`OFD_PREVIEW_FAILED = ErrorCode.OFD_PREVIEW_FAILED`）。
- 新增 `infrastructure/ofd/converter.py`：`EasyOfdConverter`（`to_pdf_sync` 延迟导入 `easyofd.OFD`：`read(path, fmt="path")` → `to_pdf()`，校验结果非空且以 `%PDF-` 开头否则 `OfdConverterError`；`async to_pdf` 经 `anyio.to_thread.run_sync` 进线程池并受并发信号量限制）。信号量按运行中事件循环懒创建 `Semaphore(2)` 并存入 `WeakKeyDictionary`（避免模块级 asyncio.Semaphore 跨 pytest 事件循环绑定报错；生产单 worker 单循环即全局上限 2）。
- 新增 `services/file_access_service.py`：`FileStream`、`get_preview_cached`、`preview_archive`、`download_archive`。PDF/JPG/PNG 直接返回原对象与规范 MIME；OFD 先查 `preview_object_key` 且对象存在则命中缓存（converted=False），否则下载原件到临时文件 → 转换 → 成功后写临时 PDF 并上传 `previews/{sha256}.pdf`、更新档案 `preview_object_key`、写审计并 commit；转换抛异常/空结果/非 `%PDF-` 时不写缓存、记 WARNING、写 failure 审计并 commit 后抛 `DomainError(OFD_PREVIEW_FAILED, 422)`；原件下载失败保留 `InfrastructureError` 不被误判为转换失败；临时文件在 `finally` 清理；下载写 `file_download` 审计后返回原始对象（OFD 不转换）。
- 新增 `api/v1/archives.py`：`GET /api/v1/archives/{id}/preview`（`file:preview`）与 `/download`（`file:download`），`StreamingResponse` 基于 `storage.iter_chunks` 流式输出；响应头 `Content-Disposition`（inline/attachment + ASCII 回退 `preview.<ext>`/`download.<ext>` + `filename*=UTF-8''<percent-encoded>`）、`X-Content-Type-Options: nosniff`、`Cache-Control: no-store, private`；`api/v1/deps.py` 增加 `get_ofd_converter` / `OfdConverterDep`（测试可 override）；`router.py` 注册 archives 路由。
- 真实 OFD 样例：`tests/fixtures/sample.ofd`（5997 字节）由 `easyofd.OFD().pdf2ofd()` 从 pymupdf 生成的单页 PDF 转换得到；`pdf2ofd` 会在当前工作目录创建 `./test` 临时目录且已存在时报 `FileExistsError`，生成时需在独立临时 cwd 运行并清理（仓库内未残留）；`to_pdf()` 成功时会自行清理 `{pid}_{uuid}.ofd` 临时文件与解压目录，但**解析失败时会在当前目录遗留**该临时文件/目录（`FileRead.unzip_file` 异常路径未清理），测试用 `monkeypatch.chdir(tmp_path)` 隔离，`.gitignore` 增加 `backend/[0-9]*_*.ofd` 与 `backend/[0-9]*_*-*-*-*-*/` 兜底；曾因 `git add -A` 误收两个遗留文件，已从 T14 提交移除并重写标签。
- 验收：`tests/unit/test_preview_service.py` 17 passed（PDF/图片直出与 MIME、审计 detail、OFD 首次转换写缓存并更新档案、二次命中缓存不转换、缓存对象丢失重转、4 类转换失败映射 422 且不缓存/失败审计/临时清理、原件缺失抛 `InfrastructureError` 不误映射、缺失档案 404、`get_preview_cached`、下载原始 OFD 不转换与审计、RFC5987 Content-Disposition 编码）；`tests/integration/test_file_access.py` 4 passed（PDF/PNG 预览与下载字节一致与响应头、审计行；OFD 转换一次+缓存复用+缓存丢失重转；转换异常与非 PDF 输出 422 降级下载原文件并可恢复；未登录 401、claims 放行、回收权限后同 token 下一请求 403、404）；`tests/integration/test_ofd_converter_real.py` 3 passed（真实 easyofd 将 sample.ofd 转为 `%PDF-`、非法文件抛 `OfdConverterError`、3 个并发行程转换成功）；`pytest tests/ -q` 342 passed；`ruff`、`mypy app`（70 files）通过。

## T15 档案详情、编辑、删除与状态流转

- `domain/repositories.py` 的 `AuditRepository` 增加 `update_detail(audit_id, detail)`（实现于 `audit_repo.py`，Fake 同步支持），用于删除后对象清理失败时回写 `storage_cleanup_failed: True`。
- `services/archive_service.py` 新增 `ArchiveUpdate`、`StatusLogView`、`ArchiveDetail`、`get_detail`、`update_archive`、`delete_archive`、`change_status`：
  - `get_detail`：档案 + 保单 + 险种 + 投保人/被保险人（脱敏实体）+ 登记人姓名 + 状态流转记录（最新在前，映射操作人姓名；用户缺失时姓名为 None，数据缺失抛 `InfrastructureError`）。
  - `update_archive`：仅 `pending_archive`/`pending_correction` 可编辑（否则 409 `ARCHIVE_NOT_EDITABLE`）；合同名称 strip 后 1~200、类别枚举、备注 ≤500 或清空；审计 `archive_update` detail `{"changed": [...]}`。
  - `delete_archive`：仅 `pending_archive`/`pending_correction`（否则 409 `ARCHIVE_NOT_DELETABLE`）；顺序为删除状态日志 → 删除档案 → 写 `archive_delete` 审计（detail 含 `archive_id`/`original_filename`/`storage_cleanup_failed: False`）→ commit → 逐个删除 MinIO 原件与预览缓存对象；对象删除失败记 ERROR 日志并把审计 detail 的 `storage_cleanup_failed` 更新为 True 后单独 commit，不回滚 DB 删除；返回是否清理失败。
  - `change_status`：`get_for_update` 行锁；拒绝 `register` 等非流转动作（400 `VALIDATION_ERROR` 字段 `action`）；原因 strip 后空白视为未填，`requires_reason` 动作缺原因抛 422 `REASON_REQUIRED`；`transition()` 判定非法流转 409 `ARCHIVE_INVALID_TRANSITION`；目标 `archived` 时 `archived_at=now`，其它目标一律置 NULL；写状态日志（from/to/action/reason/操作人/时间）与 `archive_status` 审计（detail 仅 `from`/`to`/`action`）；单事务提交。
- `schemas/archive.py` 新增 `UpdateArchiveRequest`、`StatusChangeRequest`（拒收 `register`）、`ArchivePolicyOut`、`StatusLogOut`、`ArchiveDetailOut`（复用 `CustomerBrief`/`PolicyProductBrief`，不输出 `object_key`/`preview_object_key`）。
- `api/v1/archives.py` 新增 `GET /archives/{id}`（`archive:view`）、`PATCH /archives/{id}`（`archive:update`，用 `model_fields_set` 区分 `remark` 清空）、`DELETE /archives/{id}`（`archive:delete`）、`POST /archives/{id}/status`（`archive:status`，返回最新 `ArchiveDetailOut`）。
- 环境注意：隔夜后 Docker 中间件已停止，集成测试报 MySQL `2003 WinError 1225`；`docker compose up -d` 重新拉起 MySQL/MinIO（数据卷保留）后恢复。
- 验收：`tests/unit/test_status_service.py` 38 passed（完整生命周期 6 次流转与日志/审计/`archived_at`、4 动作 × 3 种空原因 422、11 组非法流转 409 无副作用、register 动作与超长原因、缺失档案、编辑规则与两种不可编辑状态、待补正可编辑、删除成功/清理失败标记/不可删状态/缺失、详情嵌套与操作人姓名映射、数据不一致 `InfrastructureError`）；`tests/integration/test_archive_status_api.py` 4 passed（详情字段与脱敏/无内部键、编辑与清空备注/审计、归档后禁止编辑、完整状态流转与 400/409/422/404/403 错误与审计、删除与对象清理及失败标记、并发两个 `archive` 仅一个成功且仅 1 条 archive 流转日志与 1 条审计）；`pytest tests/ -q` 384 passed；`ruff`、`mypy app`（70 files）通过。

## T16 归档检索与登记人选项

- 新增 `domain/filters.py`：`ArchiveFilter`（frozen dataclass）、`PolicyNumberMode(exact|fuzzy)`、`SortField(registered_at|archived_at)`、`SortOrder(asc|desc)`、`parse_archive_filter(**query_strings)`。规则：关键字 strip 空白转 None、`id_number` 去除全部空白；`status` 逗号分隔多选去重并校验枚举；日期纯 `YYYY-MM-DD` 时 from 取 00:00:00、to 取 23:59:59，带时区 ISO 转 UTC naive；非法枚举/时间/排序字段抛 400 `VALIDATION_ERROR`（errors 字段名对应参数名）。
- `domain/entities.py` 新增 `ArchiveSearchRow`（档案 + `policy_number`/`product_name`/`policyholder_name`/`insured_name`/`registered_by_name`）；`domain/repositories.py` 的 `ArchiveRepository` 增加 `search`/`count`/`list_registrars`。
- `archive_repo.py` 实现：`holder`/`insured` 使用 `aliased(Customer)` 双别名 join；包含匹配全部用 SQLAlchemy `contains(..., autoescape=True)` 转义 `%`/`_`；证件号按摘要候选 `IN (holder, insured)` 匹配；排序白名单字段 + `id DESC` 稳定次序；分页 `limit/offset` 与独立 count；`list_registrars` 按 `users JOIN contract_archives GROUP BY` 去重并按 user id 升序。
- 新增 `services/archive_query_service.py`：`build_id_number_hashes` 对去空白后的原样与大写各计算一次 HMAC-SHA256 去重（兼容 `other` 类型保留原大小写与身份证/护照/信用代码大写存储），`search_archives`、`list_registrars`。
- `schemas/archive.py` 新增 `ArchiveListItemOut`（按 Spec 5.4 字段：id、policy_number、contract_name、category、file_ext、file_size、status、policyholder_name、insured_name、product_name、registered_by_name、registered_at、archived_at、can_preview、can_download）、`ArchiveListOut`、`RegistrarOut`；`api/v1/archives.py` 新增 `GET /api/v1/archives`（`archive:view`）与 `GET /api/v1/archives/registrars`（`archive:view`，定义在 `/{archive_id}` 之前避免被整型路径参数吞掉）；`can_preview/can_download` 由当前 Actor 权限点决定。
- 测试修正：模糊保单编号 `P-ALPHA` 同时命中 `P-ALPHA-001` 与 `P-ALPHA-002`（a3、a2、a1），增补 `alpha-001` 精确片段用例；ruff UP047/UP049 要求 PEP 695 类型参数且不能带下划线前缀（`def _parse_enum[EnumT: StrEnum]`）。
- 验收：`tests/unit/test_filters.py` 15 passed（默认值、关键字 trim/空白归一、状态逗号多选与去重/非法、纯日期起止边界、ISO 带时区转 UTC、4 类非法时间、3 类非法枚举、合法枚举、不可变）；`tests/integration/test_search_api.py` 3 passed（5 档案数据集下逐项验证全部检索条件与字段/脱敏/无内部键、通配符转义、证件号规范化摘要匹配、组合条件、400 校验；登记/归档时间排序含 MySQL NULL 次序与分页边界；未登录 401、claims 角色 200 与 can_* 标志随权限收回即时变化、权限清空后 403、登记人去重且不含未登记用户）；`pytest tests/ -q` 402 passed；`ruff`、`mypy app`（72 files）通过。

## T17 统计看板与 Excel 导出

- `domain/entities.py` 新增 `ArchiveExportRow`（档案 + 保单号/险种/投保人/被保险人/脱敏证件号/登记人姓名）；`domain/filters.py` 公开 `parse_datetime_param`（供看板 `date_from`/`date_to` 复用日期/时间边界规则，错误字段名对应接口参数名）。
- `domain/repositories.py` 的 `ArchiveRepository` 增加 `list_for_export`、`count_by_status`、`count_by_product`、`count_registered_by_month`、`count_archived_by_month`、`count_by_registrar`；`archive_repo.py` 用 SQLAlchemy 聚合实现：`by_status` 固定返回 4 状态（缺省 0）；`by_product` / `by_registrar` 按 count 降序、id 升序；月度按 `DATE_FORMAT(registered_at/archived_at, '%Y-%m')` 分组；`list_for_export` 按 `registered_at DESC, id DESC` 排序并带 limit。
- 新增 `infrastructure/export/excel.py`：`COLUMNS`（17 列：序号、保单编号、合同名称、文件类别、险种、投保人姓名、投保人证件号（脱敏）、被保险人姓名、被保险人证件号（脱敏）、文件名、格式、大小(KB)、归档状态、登记人、登记时间、归档时间、备注）、`sanitize_cell`（以 `= + - @ \t \r` 开头文本前置单引号防公式注入）、`format_utc8`（UTC→UTC+8 `YYYY-MM-DD HH:MM:SS`）、`build_archives_workbook(rows) -> BytesIO`（工作表名 `合同档案明细`，表头加粗）。
- 新增 `services/stats_service.py`：`dashboard`（`months` 1~36 校验；月度窗口按 UTC 当前月向前推 `months` 个月并补齐缺失月份为 0；四组统计共用 `ArchiveFilter` 的 `registered_from/registered_to`（按登记时间）与 `product_id` 过滤）；`export_archives`（先 count，超过 `MAX_EXPORT_ROWS=10000` 抛 422 `EXPORT_TOO_LARGE`；openpyxl 构建经 `anyio.to_thread.run_sync` 进入线程池；文件名 `合同档案明细_YYYYMMDDHHMMSS.xlsx`；写 `stats_export` 审计，detail 含 `row_count` 与不含敏感值的 `filters` 摘要（只含状态/险种/登记人 id 与是否启用各类过滤的布尔标记），同事务提交）。
- 新增 `schemas/stats.py`（`DashboardOut` 及四个切片模型）与 `api/v1/stats.py`（`GET /stats/dashboard` 需 `stats:view`；`GET /stats/archives/export` 需 `stats:export`，复用 `parse_archive_filter` 全部检索参数，响应 `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` + `Content-Disposition: attachment; filename="archives.xlsx"; filename*=UTF-8''...` + `nosniff`），`router.py` 注册 stats 路由。
- 测试修正：`openpyxl` 读回空字符串为 `None`（空归档时间/备注断言用 `in ("", None)`）；以 `=` 开头的文本均会被加 `'` 前缀，非开头等号才不处理；`test_stats_api` 中 `before_audits` 在三次成功导出之后采集，失败超限不写审计应断言总数不变；医疗险（d3/d4）状态下应为待归档 1、待补正 1；`_stats_conditions` 返回的别名类型用 `Any` 消除 mypy join 类型报错。
- 验收：`tests/unit/test_excel_export.py` 16 passed（表头与工作表名、整行字段映射与 UTC+8 时间、空可选字段与序号递增、9 组公式注入前缀与数字不受影响、工作簿内多字段公式前缀、类别/状态标签全量、UTC+8 跨日）；`tests/integration/test_stats_api.py` 3 passed（6 档案跨 3 个月数据集：看板默认/3 个月趋势/险种过滤/日期范围过滤与 0 补齐和全 4 状态返回、非法 months/date 400；401/403 与业务角色 200；导出响应头、工作簿表头与 6 行内容（公式前缀、脱敏证件号、UTC+8 时间、KB 大小）、按状态/险种过滤导出行数与顺序、超上限 422 且不写审计、`stats_export` 审计行数与摘要不含敏感值）；`pytest tests/ -q` 421 passed；`ruff`、`mypy app`（77 files）通过。

## T18 审计日志查询接口

- 新增 `schemas/audit.py`（`AuditLogOut` 11 字段、`AuditLogListOut`）、`services/audit_service.py`（`list_logs`：username trim 后委托 `AuditRepository.list_paged`，按 `created_at DESC, id DESC` 分页）、`api/v1/audit.py`（`GET /api/v1/audit-logs`，需 `audit:view`）。
- 查询参数：`username`（包含匹配，仓库内已转义 LIKE 通配符）、`action`（`AuditAction`）、`resource_type`（`AuditResourceType`）、`result`（`AuditResult`）、`date_from`/`date_to`（复用 `parse_datetime_param`：纯日期 from 取 00:00:00、to 取 23:59:59，ISO 带时区转 UTC）、`page`（≥1）、`page_size`（1~100）；非法枚举/时间/分页参数返回 400 `VALIDATION_ERROR` 且 errors 字段名对应参数名。`router.py` 注册 audit 路由。
- 测试数据构造：先经真实接口产生 register（匿名）、login_failure（未知用户）、user_create、user_approve、user_reset_password、product_create、role_permissions_update 等审计记录，再直接改写 register / login_failure 两条记录的 `created_at` 为 2026-01-15 与 2026-02-15 以稳定验证日期范围（含纯日期当日边界）。
- 阶段收尾：阶段 A（T1~T9）打 `stage-a` 标签、阶段 B（T10~T18）打 `stage-b` 标签，并将 `dev` 快进合并到 `main` 后推送。
- 验收：`tests/integration/test_audit_api.py` 2 passed（默认倒序 `(created_at, id)` 与全字段/时间 Z/request_id、响应不含密码与 bcrypt 哈希；username 包含匹配、ghost 失败记录、action/resource_type/result 过滤、组合过滤、纯日期范围与边界、分页/空页/非法 page/page_size；401、claims 403、授予 audit:view 后同 token 立即 200、业务角色 403、user_create detail 精确断言、user_reset_password detail 为 None、总数一致）；`pytest tests/ -q` 423 passed；`ruff`、`mypy app`（80 files）通过。

## T19 前端脚手架、请求封装与认证状态（阶段 C 开始）

- 新建 `frontend/`：`package.json`（Vue 3.5 + Vite 6 + Element Plus 2.9 + Axios + Vue Router + Pinia + ECharts + dayjs；dev: Vitest 2 + @vue/test-utils + jsdom + ESLint 9 + eslint-plugin-vue + globals；scripts: dev/build/test/lint）、`vite.config.js`（`@` 别名、5173 端口、`/api` 代理到 `http://localhost:8000`）、`vitest.config.js`（jsdom、globals、`TZ=Asia/Shanghai`、`src/**/__tests__/**/*.spec.js`）、`eslint.config.js`（flat config + vue recommended，关闭 `vue/multi-word-component-names`）、`index.html`、`src/main.js`、`src/App.vue`（T19 为占位，T20 换为 router-view）。
- `src/utils/constants.js`：`TOKEN_KEY='ica_token'`、`ARCHIVE_STATUS`（4 状态 label/tagType）、`FILE_CATEGORY`、`ID_TYPES`、`USER_STATUS`、`FILE_EXT`、`ARCHIVE_STATUS_ACTIONS`（按状态映射按钮与 `needReason`/`confirmText`，合法动作集合与后端 `domain/status_machine.py` 一致：pending_archive→[archive, return_correction, void]、pending_correction→[resubmit, void]、archived→[return_to_pending, void]、voided→[]；return_correction/return_to_pending/void 需原因）、`AUDIT_ACTIONS`（21 动作中文映射）、`AUDIT_RESOURCE_TYPES`、`AUDIT_RESULTS`、`CHART_COLORS`、`PAGE_SIZES`；均附 `*_OPTIONS` 下拉选项。
- `src/utils/formatting.js`：`formatDateTime`（dayjs 本地时区 `YYYY-MM-DD HH:mm:ss`，空/非法回退 fallback）、`formatDate`、`formatFileSize`（<1024 KB 为 `x.x KB`，否则 `x.xx MB`，非法/非正数 `0.0 KB`）、`extractErrorMessage`。
- `src/api/request.js`：`ApiError`（message/code/status/errors）；axios 实例 baseURL `/api/v1`、timeout 15s；请求拦截器从 localStorage 取 `ica_token` 加 `Authorization: Bearer`；响应拦截器：`responseType==='blob'` 返回完整 response，JSON 成功体解包 `data`；错误归一化（响应体解析、Blob 错误体通过 `text()` 或 `FileReader` 回退读取 JSON、无响应归 `NETWORK_ERROR`）；401 且非 `skipAuthRedirect` 调用 `setUnauthorizedHandler` 注册的处理器，423 调用 `setPasswordChangeRequiredHandler` 处理器；非 `silent` 时 `ElMessage.error(message)`；导出 `setUnauthorizedHandler`/`setPasswordChangeRequiredHandler`。
- `src/api/auth.js`：`register`（silent）、`login`（`skipAuthRedirect + silent`）、`getMe`、`changePassword`（silent）。`src/stores/auth.js`（Pinia options store）：state token（初始读 localStorage）/user/roles/permissions/menus/loaded；getters `isLoggedIn`/`isAdmin`/`hasPermission`（admin 角色恒通过）；actions `applyProfile`/`login`/`fetchMe`/`changePassword`/`logout`（清除 state 与 localStorage）。
- 安装：本机 npm registry 为 `registry.npmmirror.com`，`npm install` 成功（281 packages，出现 EBADENGINE 警告但不影响测试/构建）；`package-lock.json` 入库，`node_modules/` 与 `dist/` 被根 `.gitignore` 忽略。
- 测试坑：jsdom 下 Blob 文本读取增加 `FileReader` 回退分支后，Blob 错误体 JSON 解析用例通过；App.vue 单行内容触发 eslint `vue/singleline-html-element-content-newline` 警告，改为多行模板后 lint 0 警告。
- 验收：`cd frontend && npm test -- --run` → 4 个测试文件 33 passed（auth store 10：token 初始化/login 成功与强制改密标记/登录失败保持状态/admin 绕过/fetchMe 成功与失败/changePassword 成功与失败/登出清理；request 10：解包、Authorization 头、blob 响应、401 与 skipAuthRedirect、423、400 errors、silent、Blob 错误体、网络异常；constants 7：状态/类别/证件/用户状态/状态机按钮与后端一致/21 审计动作/配色分页；formatting 6：时间/日期/文件大小/错误消息）；`npm run lint` 无错误无警告；`npm run build` 成功（`dist` 产出，仅有 element-plus 全量引入导致的 chunk >500kB 提示，阶段收尾可优化）。

## T20 路由守卫与认证页面

- 新增 `src/router/index.js`：路由表覆盖登录 `/login`、注册 `/register`、根布局 `/`（子路由 archives、archives/:id、registration、stats、system/users、system/roles、system/products、system/audit、no-permission）、`/change-password`、`/403`、`/404` 及 catch-all 重定向 `/404`；各路由带 `meta.title` 与权限点 `meta.permission`。T21~T25 的页面暂以模块内联 `PlaceholderLayout`（`render: () => h(RouterView)`）与 `PlaceholderView.vue` 占位，后续任务逐一替换。
- 全局守卫（`setupRouterGuard`）顺序：公开页（已登录访问 login/register → `/`）→ 无 token 跳 `/login?redirect=...` → token 但 `loaded=false` 先 `fetchMe`（失败 `logout()` 并带 redirect 回登录）→ `must_change_password` 仅允许 `/change-password` → 根路径跳第一个可用菜单（无菜单 → `/no-permission`）→ `meta.permission` 不满足跳 `/403`；`afterEach` 设置 `document.title = "<title> - 保险合同电子归档系统"`。导出 `routes`、`setupRouterGuard`、`createAppRouter(history)` 便于用 `createMemoryHistory` 测试。
- `src/main.js`：安装 Pinia/Router/ElementPlus，并通过 `setUnauthorizedHandler`（`store.logout()` + 带当前路径 redirect 跳 `/login`）与 `setPasswordChangeRequiredHandler`（跳 `/change-password`）装配请求层 401/423 处理；`src/App.vue` 改为 `<router-view />`。
- 新增页面：`Login.vue`（卡片表单、回车提交、loading、内联错误提示、登录后按 `must_change_password` 跳改密页否则跳 `redirect`（仅接受以 `/` 开头且非 `//`，防开放重定向）、注册链接）、`Register.vue`（用户名/密码策略/确认密码/姓名/手机号前端校验，成功提示待审核并跳登录）、`ChangePassword.vue`（强制改密 warning 提示、新旧密码与确认校验、成功后 `fetchMe` 并回首页）、`Forbidden.vue`、`NotFound.vue`、`NoPermission.vue`（退出登录）、`PlaceholderView.vue`。
- 测试坑：lint 报 `no-useless-escape`（手机号正则字符类内 `\-` 改为 `+-`）；`eslint --fix` 自动修正 45 条模板换行/属性换行警告后 lint 0 错误 0 警告。
- 验收：`cd frontend && npm test -- --run` → 5 个测试文件 43 passed（新增 guard.spec.js 10 项：未登录带 redirect 跳登录、已登录未加载先 fetchMe、fetchMe 失败清态回登录、强制改密拦到 `/change-password`（含访问 `/login` 链式重定向）、无权限跳 `/403` 与有权限放行、admin 绕过、已登录访问 login/register 重定向首个菜单、根路径首个菜单与无菜单 `/no-permission`、未知路径 `/404` 与 document.title 设置）；`npm run lint` 无错误无警告；`npm run build` 成功（`✓ built in 9.35s`）。

## T21 主布局与通用组件

- 新增 `src/layouts/MainLayout.vue`：`el-container` 布局；侧边 `el-menu` 由 `authStore.menus` 动态生成（一级菜单：合同档案/业务登记/统计看板；系统管理四项收进 `el-sub-menu`「系统管理」）；图标按 key 映射（Files/UploadFilled/DataAnalysis/User/Key/Collection/Document/Setting）；可折叠侧栏（Fold/Expand 按钮）；顶栏显示当前 `route.meta.title` 与用户 `real_name` 下拉（修改密码 → `/change-password`；退出登录 → `store.logout()` + `/login`）；主体 `<router-view />`；`activeMenu` 对 `/archives/:id` 高亮 `/archives`。`router/index.js` 根布局由占位组件切换为 `MainLayout`（业务页面仍为 `PlaceholderView` 占位）。
- 新增通用组件：
  - `ArchiveStatusTag.vue`（`ARCHIVE_STATUS` 映射标签与 tag 类型，未知状态回退 info）、`CategoryTag.vue`（`FILE_CATEGORY` 映射）；
  - `ConfirmReasonDialog.vue`（props `modelValue/title/actionLabel/loading`；textarea maxlength 500 + 字数统计；空白原因阻止提交并显示「请填写原因」；确认 emit `confirm(trimmed)`、取消/关闭 emit `update:modelValue false`；重新打开清空输入与错误）；
  - `ArchivePreviewDialog.vue`（打开时调用 `previewArchive(id)` 获取 blob，按 `content-type` 用 iframe（PDF）或 img（图片）展示，关闭/卸载 `URL.revokeObjectURL` 释放；失败（如 422 `OFD_PREVIEW_FAILED`）展示后端消息与「下载原文件」降级按钮，点击调用 `downloadArchive(id)` + `saveBlob`）；
  - `CustomerFormFields.vue`（「选择已有客户 / 新建客户」radio 切换；已有模式：证件类型 select + 远程搜索 select（输入姓名关键字，或选择证件类型且输入≥4 位时按完整证件号精确查询 `searchCustomers`），选项显示 `姓名（证件类型 脱敏证件号）`，选中 emit `{customer_id, name, id_type, id_number_masked}`；新建模式：姓名/证件类型/证件号码/联系电话表单，输入即 emit 新客户对象）；
  - `EChart.vue` + `composables/useEChart.js`（基于 echarts 直接封装：init、`setOption(..., {notMerge:true})`、ResizeObserver 自适应（无则 window resize）、option 深度 watch 更新、卸载 dispose；透传 `chart-click` 事件）；
  - `utils/download.js`（`saveBlob(blob, filename)` 创建对象 URL → a 标签 download → click → 移除 → revoke；`openBlobPreview(blob)` 返回可 revoke 的对象 URL）。
- 为后续任务最小化预置接口模块：`src/api/archives.js` 暂仅含 `previewArchive`/`downloadArchive`（T22 扩展列表/详情等）；`src/api/customers.js` 含 `searchCustomers`（T23 继续使用）。
- 测试坑：Element Plus `el-dialog` 内容在挂载后下一 tick 才渲染，测试中 `mount` 后需 `await nextTick()` 再查找按钮/textarea；对话框默认在当前 wrapper 内渲染无需 teleport stub。
- 验收：`cd frontend && npm test -- --run` → 11 个测试文件 67 passed（新增：ArchiveStatusTag 4 状态 + 未知状态与 CategoryTag；ConfirmReasonDialog 4 项；download 3 项；CustomerFormFields 3 项；ArchivePreviewDialog 3 项（PDF iframe、图片 img、OFD 失败降级下载）；EChart 2 项）；`npm run lint` 无错误无警告；`npm run build` 成功（`✓ built in 9.32s`）。

## T22 档案列表与详情页

- 扩展 `src/api/archives.js`（`listArchives`、`listRegistrars`、`getArchive`、`updateArchive`、`deleteArchive`、`changeStatus`，保留 `previewArchive`/`downloadArchive`），新增 `src/api/products.js`（`listProducts(includeDisabled)`）；`constants.js` 增加 `ARCHIVE_ACTION_LABELS`（register/archive/return_correction/resubmit/return_to_pending/void 中文动作名）；`main.js` 注册 `v-perm` 自定义指令（按 `authStore.hasPermission` 移除无权限元素，支持字符串或数组任一权限）。
- 新增 `src/views/archiveListQuery.js`（纯函数，供 URL 同步与单测）：`createDefaultFilters`、`filtersToQuery`（trim 关键字、精确模式不写 `policy_number_mode`、status 数组逗号拼接、时间范围 Date→ISO 字符串、省略空值）、`queryToFilters`（解析数字/合法状态/ISO 时间范围，非法值回退默认）、`queryToPagination`（page/page_size 1~100 白名单排序字段 sort_by∈{registered_at,archived_at}、sort_order∈{asc,desc} 未指定降序）、`buildRouteQuery`（省略默认分页/排序）、`buildListParams`（合并筛选与 page/page_size/sort_by/sort_order）。
- 新增 `src/views/ArchiveList.vue`：筛选卡片（保单编号 + 精确/模糊、合同名称、归档状态多选；「展开更多筛选」含险种、投保人、被保险人、完整证件号、登记人下拉（来自 `/archives/registrars`）、登记时间范围、归档时间范围 Date 范围选择器）；查询/重置；表格列（保单编号、合同名称、文件类别、格式、状态、投保人、被保险人、险种、登记人、登记时间/归档时间可自定义排序、操作：详情/预览/下载）；`v-perm` 与 `row.can_preview/can_download` 控制预览/下载，业务登记按钮 `v-perm="'archive:create'"`；分页 `el-pagination`（sizes 10/20/50/100）；筛选条件与分页/排序通过 `router.replace({query})` 同步 URL，初始化从 `route.query` 还原并支持外部 query 变化（如统计下钻）重新拉取；空数据 `el-empty`；预览弹窗复用 `ArchivePreviewDialog`。
- 新增 `src/views/ArchiveDetail.vue`：加载详情（`getArchive`）；档案信息与保单/客户信息 `el-descriptions`（客户脱敏证件号 + 证件类型中文 + 联系电话；时间格式化；SHA-256 等宽展示）；操作区：预览、下载、编辑（仅待归档/待补正 → 对话框修改合同名称/类别/备注，`PATCH` 后刷新）、状态按钮（由 `ARCHIVE_STATUS_ACTIONS[status]` 生成，需原因动作弹 `ConfirmReasonDialog`，否则 `ElMessageBox.confirm`，成功后用返回的最新详情刷新）、删除（仅待归档/待补正，二次确认，`storage_cleanup_failed` 时警告提示）；状态流转 `el-timeline` 展示动作中文、from→to 中文、操作人姓名、原因、时间；加载失败展示 `el-alert` + 返回列表按钮。
- `router/index.js`：`/archives` 与 `/archives/:id` 由占位组件切换为真实 `ArchiveList` / `ArchiveDetail`（懒加载）。
- 测试坑：`ArchiveDetail.vue` 中 `reasonTitle` 同时声明为 ref 与 computed 导致解析报错，删除 ref 声明后通过；预览弹窗测试点击下载会触发 jsdom anchor 导航提示，测试中 spy `HTMLAnchorElement.prototype.click` 消除噪声。
- 验收：`cd frontend && npm test -- --run` → 12 个测试文件 76 passed（新增 `src/views/__tests__/archiveList.spec.js` 9 项：默认筛选、序列化去空/trim/模糊模式/时间范围 ISO、精确模式与空条件、URL 参数解析、非法参数回退、往返一致、分页排序默认与非法回退、`buildRouteQuery` 省略默认值、`buildListParams`）；`npm run lint` 无错误无警告；`npm run build` 成功（`✓ built in 9.45s`）。

## T23 业务登记向导页

- 新增 `src/api/policies.js`：`lookupPolicy(policyNumber)`（`silent`，页面内联错误）、`registerPolicy(payload)`（`silent`）、`getPolicy`、`updatePolicy`、`uploadArchives(policyId, formData)`（timeout 60s、`silent`；axios 自动生成 multipart boundary）。`src/api/customers.js` 继续提供 `searchCustomers` 供客户表单远程搜索。
- 新增 `src/utils/uploadValidation.js`（纯函数）：`ALLOWED_EXTENSIONS`、`MAX_UPLOAD_FILES=10`、`MAX_UPLOAD_SIZE_BYTES=20MB`、`getFileExtension`（大小写/路径/无扩展名）、`defaultContractName`（去扩展名）、`isAllowedExtension`、`validateFile`（格式白名单、空文件、大小上限）、`validateFiles`（逐文件行级错误 + 已有数量计入的 10 个上限）、`buildUploadMetadata`（trim contract_name/remark，空备注转 null）。
- 新增 `src/views/Registration.vue`：`el-steps` 三步向导。
  - 第 1 步：模式切换「新建保单登记 / 已有保单补充上传」。已有模式：保单编号查询 `lookupPolicy`（`NOT_FOUND` 显示「未找到该保单」），成功后展示保单摘要（编号/险种/投保人/被保险人/生效终止日）再进入下一步；新建模式：保单表单（编号 pattern、险种下拉（仅启用险种，来自 `listProducts`）、生效日/终止日（自定义校验终止日 ≥ 生效日）、备注）+ 投保人/被保险人两个 `CustomerFormFields`；提交时已有客户只发送 `{customer_id}`（匹配后端 `ExistingCustomerRef` `extra="forbid"`），新建客户发送 `{name,id_type,id_number,phone}`（空电话转 null）；`POLICY_NUMBER_EXISTS` 显示切换模式的提示；其余错误取 `errors[0].message` 或 `message` 内联展示。
  - 第 2 步：保单摘要卡片；`el-upload`（drag、multiple、自动上传关闭、accept 白名单）选文件即校验（复用 `validateFiles`，非法文件/超 10 个给出错误提示并拒绝加入）；每个文件一行元数据（默认合同名称=去扩展名文件名、文件类别默认主合同、备注可选，可移除）；提交时校验至少 1 个文件且合同名称非空，构建 `FormData`（`metadata` JSON 数组 + 多个 `files` 按顺序 append 原文件与文件名）调用 `uploadArchives`，失败展示后端字段错误/消息并保留列表以便移除重试；支持「返回登记首页」重置。
  - 第 3 步：`el-result` 成功提示 + 本次生成档案表格（合同名称、类别、状态、查看详情），按钮「查看档案列表」「再登记一份保单」。
- `router/index.js`：`/registration` 由占位组件切换为真实 `Registration.vue`（懒加载）。
- 验收：`cd frontend && npm test -- --run` → 13 个测试文件 84 passed（新增 `src/utils/__tests__/uploadValidation.spec.js` 8 项：常量、扩展名提取（大小写/路径/无扩展名/隐藏文件）、默认合同名、白名单判定、validateFile 全分支、validateFiles 混合行级错误与 10 个上限（含已有数量）、buildUploadMetadata）；`npm run lint` 无错误无警告；`npm run build` 成功（`✓ built in 10.12s`）。

## T24 统计看板页

- 新增 `src/api/stats.js`：`getDashboard(params)`、`exportArchives(params)`（blob、timeout 60s）。
- 新增 `src/utils/drilldown.js`（纯函数）：`monthRangeToIso('YYYY-MM')` 计算 UTC 月份首尾（`from` 为当月 1 日 `00:00:00.000Z`，`to` 为当月最后一日 `23:59:59.999Z`，校验格式与月份 1~12，覆盖平年/闰年二月与跨年）；`buildStatusDrilldown(status)` → `/archives?status=...`；`buildProductDrilldown(productId)` → `product_id`；`buildRegistrarDrilldown(userId)` → `registered_by`；`buildMonthlyRegisteredDrilldown(month)` → `registered_from/registered_to`；`buildMonthlyArchivedDrilldown(month)` → `status=archived` + `archived_from/archived_to`。
- 新增 `src/views/StatsDashboard.vue`：筛选区（登记时间日期范围 `value-format="YYYY-MM-DD"`、险种下拉（`listProducts(true)` 含停用险种供历史筛选）、趋势月数 6/12/24 默认 12、查询按钮、`v-perm="'stats:export'"` 导出明细按钮）；顶部 4 个状态计数卡片（待归档/待补正/已归档/已作废，来自 `by_status`，点击下钻状态）；2×2 图表网格均用 `EChart` 组件：状态分布环形饼图（数据项带 `status` 点击下钻）、险种分布柱状图（数据项带 `product_id`）、月度登记/归档双折线（点击数据点按 `seriesName` 区分下钻登记或归档时间范围）、业务人员登记量横向柱状图（数据项带 `user_id` 下钻）；配色统一 `CHART_COLORS`；加载中 `v-loading` 透传 EChart；导出调用 `exportArchives({product_id?, registered_from?, registered_to?})`（看板筛选 `date_from/date_to` 对应导出接口的 `registered_from/registered_to`），从响应 `Content-Disposition` 解析 `filename*=UTF-8''` 文件名（失败回退 `合同档案明细_YYYYMMDDHHmmss.xlsx`）并 `saveBlob`。
- `router/index.js`：`/stats` 由占位组件切换为真实 `StatsDashboard.vue`（懒加载）。
- 验收：`cd frontend && npm test -- --run` → 14 个测试文件 90 passed（新增 `src/utils/__tests__/drilldown.spec.js` 6 项：状态下钻、险种/登记人下钻、UTC 月份首尾（平年 2 月/闰年 2 月/12 月/1 月）、非法月份抛错、月度登记下钻、月度归档下钻）；`npm run lint` 无错误无警告；`npm run build` 成功（`✓ built in 14.30s`）。

## T25 系统管理页面

- 新增接口模块：`src/api/users.js`（`listUsers`/`createUser`/`updateUser`/`approveUser`/`resetPassword`）、`src/api/roles.js`（`listRoles`/`updateRolePermissions`）、`src/api/permissions.js`（`listPermissions`）、`src/api/audit.js`（`listAuditLogs`）；`src/api/products.js` 扩展 `createProduct`/`updateProduct`/`updateProductStatus`。
- 新增 `src/views/system/UserManagement.vue`：状态/关键字筛选分页；表格（用户名/姓名/手机号/角色 tag/状态 tag/创建时间/操作：待审核行显示「审核」、编辑、重置密码）；新建用户对话框（用户名 pattern、初始密码策略、姓名、手机号选填、角色多选必选）；审核对话框（只读用户信息 + 角色多选必选 → `approveUser`）；编辑对话框（姓名/手机号/角色多选/状态 active|disabled，后端 `LAST_ADMIN_PROTECTED`/`CANNOT_DISABLE_SELF` 等经全局拦截器提示）；重置密码对话框（新密码策略 + 确认一致）；成功提示文案与 Spec 8.5.8 一致。
- 新增 `src/views/system/RolePermission.vue`：左右布局；左侧角色卡片列表（名称/code/描述/权限点数量，admin 显示「固定全部权限」标签）；右侧按 `module` 分组的权限点 `el-checkbox-group`（名称 + code + 菜单/操作标签）；选中 admin 时全部勾选且禁用并显示固定权限提示；保存需 `ElMessageBox.confirm` 后调用 `updateRolePermissions(id,{permission_ids})`，成功提示「保存成功，权限变更将在用户下次操作时生效」并刷新角色；普通角色显示「权限变更将在用户下一次操作时生效」提示。
- 新增 `src/views/system/ProductManagement.vue`：险种表格（编码/名称/状态 tag/更新时间/编辑/启停）；新增与编辑对话框（code `^[A-Za-z0-9_]{2,50}$`、name 1~100）；启停二次确认后 `PATCH /products/{id}/status`。
- 新增 `src/views/system/AuditLog.vue`：筛选（用户名、动作 `AUDIT_ACTION_OPTIONS`、资源类型 `AUDIT_RESOURCE_OPTIONS`、结果 `AUDIT_RESULT_OPTIONS`、datetimerange 转 ISO `date_from/date_to`）；只读表格（展开行格式化 JSON 详情、时间/用户名/动作中文/资源类型中文/资源 ID/结果 tag/IP/request_id）；分页。
- `router/index.js`：四个系统管理路由全部切换为真实页面（懒加载），删除不再使用的 `PlaceholderView.vue`；全部 11 个业务/系统页面与 6 个认证/异常页均已就位。
- 验收：`cd frontend && npm test -- --run` → 14 个测试文件 90 passed；`npm run lint` 无错误无警告；`npm run build` 成功（`✓ built in 13.66s`）。

## T26 联调收尾与文档归档

- 浏览器联调（Playwright，后端 127.0.0.1:8000 + 前端 127.0.0.1:5173，Compose 中的开发库 `insurance_archive`）：
  1. 未登录访问 `/` 重定向 `/login?redirect=/`；`admin` 使用种子初始密码登录后被强制跳 `/change-password`（warning 提示），改密成功后跳 `/archives`；主布局侧边菜单与空表格正常渲染。
  2. 业务登记向导：切到「已有保单补充上传」→ 查询保单 `P-UI-20261217-1` 显示脱敏摘要 → 下一步上传 `smoke_contract.pdf`（默认合同名取文件名去扩展名，改为「UI联调主合同」）→ 提交生成档案 id=1（待归档）→ 查看详情。
  3. 档案详情：脱敏证件号、SHA-256、状态「待归档」、操作按钮与状态时间线（登记）正常；点击「归档确认」→ 确认后报 400 参数校验失败。定位为 `ArchiveDetail.vue` 把 `ARCHIVE_STATUS_ACTIONS` 配置对象整体当 `action` 提交（见下）。
  4. 修复后：详情页「归档确认」成功（已归档，按钮变为退回待归档/作废，时间线新增归档确认）；「退回待归档」弹原因对话框，填原因提交成功（状态回到待归档，时间线记录原因「浏览器联调退回」）。
  5. 档案列表：默认显示 1 条档案；带 `policy_number=P-UI-20261217-1&status=pending_archive` 查询回填筛选并命中；列表「预览」打开弹窗并加载 blob PDF。
  6. 统计看板：4 张 ECharts 图表 canvas 正常渲染，状态卡片计数（待归档 1）与接口一致。
  7. 系统管理：用户管理（admin 列表）、角色权限设置（4 角色卡片与权限点勾选）、险种字典（5 险种）、审计日志（9 条，含预览/状态流转）均正常渲染。
  8. 修复后页面控制台 0 个 error（历史 2 条为修复前的 favicon 404 与 400）；后端访问日志全部 200，`backend/logs/app.log` 50 条访问日志，无密码/Token 泄漏。
- 联调 bug 修复：`ArchiveDetail.vue::executeStatusAction` 原 `const payload = { action }`（`action` 为配置对象）导致 400；新增纯函数 `frontend/src/utils/archiveActions.js::buildStatusPayload(actionConfig, reason)` 取 `actionConfig?.action` 并 trim 可选 reason，`ArchiveDetail.vue` 改用该函数；新增回归测试 `frontend/src/utils/__tests__/archiveActions.spec.js`（3 项）。
- 其他小修：`frontend/index.html` 增加 `<link rel="icon" href="data:," />` 消除 favicon 404；`.gitignore` 增加 `.playwright-mcp/`（浏览器联调产物与样例 PDF 不入库）。
- 文档：新增根 `README.md`（结构、快速开始、默认管理员说明不含真实密码、门禁命令、功能、安全要点、常见问题）；`.env.example` 终检覆盖 `config.py` 全部必填字段；新增 `.claude/knowledge/INDEX.md` 与 7 篇主题归档；`tasks.md` T1~T26 全部勾选；`spec.md` 状态更新为已完成。
- 最终门禁：后端 `ruff` All checks passed、`mypy app` 80 files 无问题、`pytest --cov=app.domain --cov=app.services --cov-fail-under=80` → 423 passed，覆盖率 96.49%（stats_service.py 77% 低于单文件但总覆盖达标）；前端 `npm test -- --run` → 15 文件 93 passed、`npm run lint` 无错误无警告、`npm run build` 成功（`✓ built in 13.54s`，仅有 >500kB chunk 体积提示，非错误）。
- 本地联调环境备注：开发库 admin 密码在联调中改为本机临时密码（不入库/不写入文档）；本地新增测试保单 `P-UI-20261217-1` 与档案 id=1（状态待归档）。
- 审查整改（两阶段只读子代理审查后）：README 补齐停止/重置步骤与 FAQ（Python 版本、Docker 未启动、端口占用）；`.env.example` 中 `JWT_SECRET_KEY`/`ID_HASH_SECRET`/`ADMIN_PASSWORD` 占位值改为故意不满足校验（`change-me`），避免复制后漏改即以弱密钥启动。
- DoD 清单：
  - [x] 相关测试全部通过（后端 423 passed，前端 15 文件 93 passed），附真实命令与输出摘要
  - [x] lint / 类型检查通过（ruff All checks passed、mypy 80 files 无问题、eslint 无错误无警告）
  - [x] 构建通过（`npm run build` ✓ built in 13.54s）
  - [x] 日志检查：控制台 + `backend/logs/app.log` 双输出、无报错、已脱敏
  - [x] 前端页面已用 Playwright 浏览器验证主流程（登录/强制改密 → 业务登记上传 → 详情与状态流转 → 检索与预览 → 统计看板 → 系统管理四页），修复状态按钮 payload bug 并复验
  - [x] 两阶段审查通过（Spec 符合性 + 代码质量/安全，只读子代理）；敏感代码安全复查通过（无密钥泄漏、上传/下载/权限/审计链路复查）
  - [x] Spec / tasks / log 已同步（spec 状态已完成、tasks T1~T26 全勾选），Knowledge 已归档（INDEX + 7 篇）；无无关改动、无敏感信息






















