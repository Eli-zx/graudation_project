# Tasks: 保险合同电子归档系统

> 依据：`.claude/specs/insurance-contract-archive/spec.md`（4 段全部完成）。
> 执行约定：默认**一次只做一个任务**，完成即按模板汇报并附真实命令输出，经确认后再做下一个；严格按任务范围执行，计划外细节立即停下提问；每个任务在用户要求时单独提交一次。
> 验收命令均在**仓库根目录**执行。

## 阶段 A：后端基础

- [ ] T1：工程脚手架与中间件编排 | 依赖：无 | 文件：`docker-compose.yml`（mysql:8.0、minio、minio-init 建桶）、`.env.example`、`.gitignore`、`backend/pyproject.toml`（uv 依赖与 ruff/mypy/pytest 配置）、`backend/app/core/config.py`（`Settings`、`get_settings()`，必填密钥无默认值）、`backend/app/main.py`（`create_app()`、`GET /health`）、`backend/tests/unit/test_config.py`、`backend/tests/unit/test_health.py` | 验收：`docker compose up -d` 后 MySQL/MinIO healthy 且桶存在；`cd backend && uv run pytest tests/unit -v` 全绿（缺密钥启动失败、`/health` 返回 `{"status":"ok"}`）；`cd backend && uv run ruff check . && uv run mypy app` 通过；依赖许可证与漏洞核查结果写入 `log.md`

- [ ] T2：数据模型与初始 Alembic 迁移 | 依赖：T1 | 文件：`backend/app/infrastructure/db/base.py`（`Base`、时间戳 mixin）、`backend/app/infrastructure/db/session.py`（`async_engine`、`AsyncSessionLocal`、`get_session()`）、`backend/app/infrastructure/db/models.py`（11 张表 ORM 模型，含 CHECK/唯一约束/索引）、`backend/alembic.ini`、`backend/alembic/env.py`（异步引擎）、`backend/alembic/versions/0001_initial.py`、`backend/tests/integration/conftest.py`（测试库引擎与建表夹具）、`backend/tests/integration/test_migrations.py` | 验收：对 `insurance_archive_test` 执行 `uv run alembic upgrade head` 后 11 张表及约束/索引与 Spec 4.2 一致；`downgrade base` 后可再次 `upgrade head`；集成测试通过

- [ ] T3：领域层纯逻辑 | 依赖：无 | 文件：`backend/app/domain/enums.py`（`ArchiveStatus`、`StatusAction`、`FileCategory`、`IdType`、`UserStatus` 等）、`backend/app/domain/errors.py`（`AppError`/`DomainError`/`AuthError`/`InfrastructureError` 与错误码常量）、`backend/app/domain/status_machine.py`（`TRANSITIONS`、`REASON_REQUIRED`、`transition(current, action) -> ArchiveStatus`）、`backend/app/domain/identity.py`（`normalize_id_number`、`validate_id_number`、`mask_id_number`、`validate_password_policy`）、`backend/app/domain/file_rules.py`（`ALLOWED_EXTENSIONS`、`validate_declared_mime`、`detect_file_type(temp_path, filename, declared_mime) -> DetectedFile`）、`backend/tests/unit/test_status_machine.py`、`test_identity.py`、`test_file_rules.py` | 验收：单测覆盖全部合法/非法状态流转、3 类必填原因、脱敏边界（≤8/9 位）、4 类证件校验、PDF/OFD/JPG/PNG 魔数与伪造扩展名；全部通过

- [ ] T4：统一异常处理、日志与 request_id 中间件 | 依赖：T1、T3 | 文件：`backend/app/core/exceptions.py`（`register_exception_handlers(app)`：AppError/RequestValidationError/IntegrityError/HTTPException/兜底 Exception）、`backend/app/core/logging.py`（`setup_logging(settings)`、`request_id_ctx`、loguru 双输出与注入）、`backend/app/core/middleware.py`（`RequestIdMiddleware`、`AccessLogMiddleware`）、`backend/app/main.py`（装配中间件与处理器）、`backend/tests/unit/test_exceptions.py`、`backend/tests/unit/test_request_id.py` | 验收：错误体格式 `{code,message,request_id}`、500 不含堆栈、响应头 `X-Request-Id`；单测通过

- [ ] T5：领域实体、仓储接口与用户/RBAC 仓储实现 | 依赖：T2、T3 | 文件：`backend/app/domain/entities.py`（`User`、`Role`、`Permission`、`Customer`、`InsuranceProduct`、`Policy`、`ContractArchive`、`StatusLog`、`AuditLog` 等不可变 dataclass）、`backend/app/domain/repositories.py`（各仓储 `Protocol`，方法均为 `async def`）、`backend/app/infrastructure/db/repositories/user_repo.py`（`SqlAlchemyUserRepository`：`get_by_id`、`get_by_username`、`get_by_username_exists`、`list_paged`、`create`、`update`、`set_roles`、`count_active_admins`）、`backend/app/infrastructure/db/repositories/role_repo.py`（`SqlAlchemyRoleRepository`、`SqlAlchemyPermissionRepository`：`list_roles_with_permissions`、`get_permission_codes_for_user`、`replace_role_permissions`）、`backend/tests/integration/test_user_rbac_repos.py` | 验收：集成测试验证多角色权限并集、admin 全权限、角色权限全量替换；通过

- [ ] T6：安全工具与认证依赖 | 依赖：T1、T3、T5 | 文件：`backend/app/core/security.py`（`hash_password`、`verify_password`、`create_access_token`、`decode_access_token`、`FernetCipher`、`IdNumberHasher.hash`；bcrypt 经线程池）、`backend/app/core/deps.py`（`Actor`、`get_db()`、`get_current_user()`、`require_permission(*codes, any_of=False)`）、`backend/tests/unit/test_security.py`、`backend/tests/unit/test_deps_permissions.py` | 验收：单测覆盖 bcrypt 往返、JWT 有效/过期/无效区分、Fernet 往返、HMAC 确定性、`must_change_password` 423 门禁、缺权限 403、admin 恒通过；通过

- [ ] T7：认证用例与接口（注册/登录/me/改密）+ 审计写入 | 依赖：T4、T5、T6 | 文件：`backend/app/schemas/auth.py`、`backend/app/services/auth_service.py`（`register_user`、`login`、`get_me`、`change_password`）、`backend/app/api/v1/auth.py`、`backend/app/infrastructure/db/repositories/audit_repo.py`（`record(...)`）、`backend/tests/unit/test_auth_service.py`、`backend/tests/integration/test_auth_api.py` | 验收：集成测试覆盖注册→待审核登录被拒→正常登录→强制改密→me 返回权限与菜单、错误密码统一 `AUTH_INVALID_CREDENTIALS`、审计记录写入；通过

- [ ] T8：种子脚本 | 依赖：T2、T5、T6 | 文件：`backend/app/seed.py`（`seed_all(session_factory, settings)` 幂等：权限点、预置角色与权限、admin 同步全权限、默认管理员、示例险种）、`backend/tests/integration/test_seed.py` | 验收：连续执行两次结果一致；第二次不覆盖非管理员角色已调整的权限点；admin 创建后 `must_change_password=True`；集成测试通过

- [ ] T9：用户管理与角色权限配置接口 | 依赖：T7、T8 | 文件：`backend/app/schemas/user.py`、`role.py`、`backend/app/services/user_service.py`（`list_users`、`create_user`、`update_user`、`approve_user`、`reset_password`）、`backend/app/services/role_service.py`（`list_roles`、`list_permissions`、`set_role_permissions`）、`backend/app/api/v1/users.py`、`roles.py`、`permissions.py`、`backend/tests/unit/test_user_rules.py`、`backend/tests/integration/test_user_role_api.py` | 验收：单测/集成覆盖不能停用自己、最后一个管理员保护、审核仅限 pending、admin 角色不可改、权限点变更对下次请求生效；通过

## 阶段 B：后端业务

- [ ] T10：业务仓储与存储接口 | 依赖：T5、T6 | 文件：`backend/app/domain/storage.py`（`Storage` Protocol）、`backend/app/infrastructure/db/repositories/customer_repo.py`、`policy_repo.py`、`archive_repo.py`（含 `get_for_update`）、`status_log_repo.py`、`product_repo.py`、`backend/tests/fakes.py`（`FakeStorage`、`InMemory*Repository` 可复用测试替身）、`backend/tests/integration/test_business_repos.py` | 验收：仓储 CRUD、客户按 `(id_type, id_number_hash)` 查询、档案 `SELECT ... FOR UPDATE` 行为集成测试通过

- [ ] T11：险种字典、客户搜索与保单登记/查询/修改 | 依赖：T6、T7、T10 | 文件：`backend/app/schemas/product.py`、`customer.py`、`policy.py`、`backend/app/services/product_service.py`、`customer_service.py`（`search_customers`、`find_or_create_customer`）、`policy_service.py`（`register_policy`、`lookup_policy`、`get_policy`、`update_policy`）、`backend/app/api/v1/products.py`、`customers.py`、`policies.py`、`backend/tests/unit/test_policy_service.py`、`backend/tests/integration/test_policy_api.py` | 验收：覆盖客户复用不覆盖原信息、证件号加密/摘要/脱敏入库、保单编号重复 409、终止日早于生效日拒绝、停用险种拒绝、已归档锁保单、`/policies/lookup`；通过

- [ ] T12：文件校验器与 MinIO 存储适配 | 依赖：T10 | 文件：`backend/app/infrastructure/files/validator.py`（`stream_to_temp_and_validate(upload, max_bytes) -> ValidatedFile`，边读边计数/SHA-256）、`backend/app/infrastructure/storage/minio_storage.py`（`MinioStorage` 实现 `Storage`，所有 SDK 调用经 `anyio.to_thread.run_sync`）、`backend/tests/unit/test_validator.py`、`backend/tests/integration/test_minio_storage.py`（真实测试桶契约测试） | 验收：单测覆盖超限流式中止、空文件、伪造扩展名、OFD ZIP 根校验、文件名清洗；集成测试 put/get/remove 与桶内对象一致；通过

- [ ] T13：多文件上传流水线与接口 | 依赖：T11、T12 | 文件：`backend/app/schemas/archive.py`（`UploadMetadata`、`ArchiveOut`）、`backend/app/services/archive_service.py`（`upload_archives(policy_id, metadata, uploads, actor)`：全成全败 + MinIO 补偿 + 状态日志 + 审计）、`backend/app/api/v1/policies.py`（新增 `POST /policies/{id}/archives`）、`backend/tests/unit/test_upload_service.py`（FakeStorage 验证补偿删除）、`backend/tests/integration/test_upload_api.py` | 验收：单测覆盖第 N 个文件非法时无对象残留、DB 失败补偿删除；集成测试上传 PDF/PNG/OFD 通过、数量不匹配/超限/伪造返回对应错误码；通过

- [ ] T14：预览、下载与 OFD 转换适配 | 依赖：T13 | 文件：`backend/app/domain/ofd.py`（`OfdConverter` Protocol、`OFD_PREVIEW_FAILED`）、`backend/app/infrastructure/ofd/converter.py`（`EasyOfdConverter.to_pdf(src_path) -> bytes`，信号量(2)）、`backend/app/services/file_access_service.py`（`preview`、`download`、`get_preview_cached`）、`backend/app/api/v1/archives.py`（preview/download 路由）、`backend/tests/unit/test_preview_service.py`、`backend/tests/integration/test_file_access.py`、`backend/tests/fixtures/sample.ofd`、`backend/tests/integration/test_ofd_converter_real.py` | 验收：集成测试验证 PDF/图片线上预览头与字节一致、OFD 成功路径（Fake 转换器）写缓存键二次预览不再转换、转换失败返回 `OFD_PREVIEW_FAILED`、未授权 401/403、审计 `file_preview`/`file_download`；真实 easyofd 冒烟测试通过（若无法取得合规样例，停下汇报而非跳过）；通过

- [ ] T15：档案详情、编辑、删除与状态流转 | 依赖：T13 | 文件：`backend/app/services/archive_service.py`（新增 `get_detail`、`update_archive`、`delete_archive`、`change_status` 含 `get_for_update` 行锁）、`backend/app/api/v1/archives.py`（详情/PATCH/DELETE/status 路由）、`backend/app/schemas/archive.py`（`StatusChangeRequest`、`ArchiveDetail`、状态历史）、`backend/tests/unit/test_status_service.py`、`backend/tests/integration/test_archive_status_api.py` | 验收：全部合法流转与非法流转、原因必填/空白拒绝、`archived_at` 置位与清空、已归档不可编辑删除、删除补偿日志；并发双请求同一档案仅一个成功；通过

- [ ] T16：归档检索与登记人选项 | 依赖：T15 | 文件：`backend/app/domain/filters.py`（`ArchiveFilter` 与解析规则）、`backend/app/infrastructure/db/repositories/archive_repo.py`（`search(filter, page, page_size, sort)`、`count(filter)`、`list_registrars()`）、`backend/app/services/archive_query_service.py`、`backend/app/api/v1/archives.py`（`GET /archives`、`GET /archives/registrars`）、`backend/tests/unit/test_filters.py`、`backend/tests/integration/test_search_api.py` | 验收：集成测试覆盖 5.4 全部条件组合、保单编号精确/模糊、LIKE 通配符转义、证件号摘要精确匹配、分页与排序、`can_preview/can_download`；通过

- [ ] T17：统计看板与 Excel 导出 | 依赖：T16 | 文件：`backend/app/schemas/stats.py`、`backend/app/infrastructure/export/excel.py`（`build_archives_workbook(rows) -> BytesIO`、`sanitize_cell`）、`backend/app/services/stats_service.py`（`dashboard(filters)`、`export(filters)`）、`backend/app/api/v1/stats.py`、`backend/tests/unit/test_excel_export.py`、`backend/tests/integration/test_stats_api.py` | 验收：四类统计口径、缺失月份补 0、导出 >10000 行拒绝、Excel 列与脱敏值、公式注入前置 `'`、`stats_export` 审计；通过

- [ ] T18：审计日志查询接口 | 依赖：T7 | 文件：`backend/app/services/audit_service.py`（`list_logs(filters, page, page_size)`）、`backend/app/api/v1/audit.py`、`backend/app/schemas/audit.py`、`backend/tests/integration/test_audit_api.py` | 验收：集成测试覆盖筛选、分页、倒序、权限点 `audit:view`；通过

## 阶段 C：前端

- [ ] T19：前端脚手架、请求封装与认证状态 | 依赖：T7（接口契约） | 文件：`frontend/package.json`、`vite.config.js`、`vitest.config.js`、`eslint.config.js`、`index.html`、`src/main.js`、`src/App.vue`、`src/api/request.js`、`src/api/auth.js`、`src/stores/auth.js`、`src/utils/constants.js`、`src/utils/formatting.js`、`src/stores/__tests__/auth.spec.js`、`src/utils/__tests__/constants.spec.js` | 验收：`cd frontend && npm test -- --run` 通过（auth store 状态流转与 401/423 处理 mock 测试、状态机按钮配置与后端一致、格式化函数）；`npm run lint` 通过

- [ ] T20：前端路由守卫与认证页面 | 依赖：T19 | 文件：`frontend/src/router/index.js`（路由表 + 全局守卫）、`src/views/Login.vue`、`Register.vue`、`ChangePassword.vue`、`Forbidden.vue`、`NotFound.vue`、`NoPermission.vue`、`src/router/__tests__/guard.spec.js` | 验收：守卫单测覆盖未登录跳转、强制改密拦截、无权限跳 403、已登录访问登录页重定向；vitest/lint 通过

- [ ] T21：主布局与通用组件 | 依赖：T19、T20 | 文件：`frontend/src/layouts/MainLayout.vue`、`src/components/ArchiveStatusTag.vue`、`CategoryTag.vue`、`ConfirmReasonDialog.vue`、`ArchivePreviewDialog.vue`、`CustomerFormFields.vue`、`EChart.vue`、`src/composables/useEChart.js`、`src/utils/download.js`、`src/components/__tests__/` 下对应组件测试 | 验收：组件单测覆盖状态标签 4 态、原因弹窗空值阻止与 emit、下载工具 objectURL 释放；vitest/lint 通过

- [ ] T22：档案列表与详情页 | 依赖：T21、T16、T15 | 文件：`frontend/src/views/ArchiveList.vue`、`src/views/ArchiveDetail.vue`、`src/api/archives.js`、`src/api/products.js`、`src/views/__tests__/archiveList.spec.js`（筛选 URL 同步纯函数） | 验收：vitest/lint 通过；浏览器人工验证筛选、分页、预览、下载、详情状态操作（DoD 阶段统一验证）

- [ ] T23：业务登记向导页 | 依赖：T21、T11、T13 | 文件：`frontend/src/views/Registration.vue`、`src/api/policies.js`、`src/api/customers.js`、`src/utils/uploadValidation.js`（文件数量/扩展名/大小前端校验纯函数）、`src/utils/__tests__/uploadValidation.spec.js` | 验收：上传校验纯函数单测通过；vitest/lint 通过；浏览器验证新建与已有保单补充上传两条路径

- [ ] T24：统计看板页 | 依赖：T21、T17 | 文件：`frontend/src/views/StatsDashboard.vue`、`src/api/stats.js`、`src/utils/drilldown.js`（下钻参数映射纯函数）、`src/utils/__tests__/drilldown.spec.js` | 验收：下钻映射单测通过；vitest/lint 通过；浏览器验证四图与导出

- [ ] T25：系统管理页面 | 依赖：T21、T9、T11、T18 | 文件：`frontend/src/views/system/UserManagement.vue`、`RolePermission.vue`、`ProductManagement.vue`、`AuditLog.vue`、`src/api/users.js`、`roles.js`、`permissions.js`、`audit.js` | 验收：vitest/lint 通过；浏览器验证用户审核与角色权限调整即时生效

- [ ] T26：联调收尾与文档归档 | 依赖：全部 | 文件：`README.md`（项目结构、启动步骤、测试命令、默认账号说明不含真实密码）、`.env.example` 终检、`.claude/specs/insurance-contract-archive/log.md` 复盘、`.claude/knowledge/INDEX.md` 与按需归档条目 | 验收：第 0 节全部门禁命令真实输出通过；浏览器验证主流程并记录；DoD 清单逐项勾选完成
