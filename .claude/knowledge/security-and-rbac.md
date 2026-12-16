# 安全设计与 RBAC 约定

- **权限即时生效**：JWT payload 只含 `{sub, iat, exp, jti}`，不内嵌权限；每个请求由 `core/deps.py::get_current_user` 重新查库加载用户状态与权限点（多角色并集，`admin` 角色恒拥有全部权限）。停用用户或调整角色权限后，下一次请求即生效。
- **强制改密门禁（423）**：`must_change_password=True` 的用户访问业务接口返回 423 `PASSWORD_CHANGE_REQUIRED`；`require_permission` 只放行白名单 `/api/v1/auth/me`、`/api/v1/auth/password`、`/api/v1/auth/login`。新注册用户初始状态为 pending（待审核），无法登录；管理员审核通过并分配角色后才能登录。
- **角色保护**：`admin` 角色固定拥有全部权限，不可编辑/删除；种子脚本每次运行都会把 admin 的权限点同步回全集，同时保留其他角色已调整的权限。`user_service` 禁止停用自己（`CANNOT_DISABLE_SELF`）与停用/降级最后一个启用管理员（`LAST_ADMIN_PROTECTED`）。
- **证件号处理**：入库三列——`id_number_encrypted`（Fernet）、`id_number_hash`（HMAC-SHA256，用于精确检索，查询时同时尝试原文与大写两种候选）、`id_number_masked`（展示用，≤8 位全遮，9 位以上保留前 3 后 4）。接口与日志不输出明文证件号；导出 Excel 只写脱敏值。
- **审计**：登录、用户/角色权限变更、档案状态流转、文件上传/预览/下载/删除、统计导出均写 `audit_logs`（操作人、动作、资源类型/ID、结果、详情、IP、request_id）。下载/预览等读操作也记录。
- **日志脱敏**：`core/logging.py` 的 `redact_mapping` 与 loguru patcher 对 password/token/secret/authorization 等键脱敏；访问日志只记方法、路径、状态码、耗时、user_id、request_id。
- **错误信封**：统一 `{code, message, request_id[, errors]}`；500 不返回堆栈。
- **上传校验**：白名单扩展名 + 声明 MIME + 内容魔数（PDF/OFD ZIP 根 `OFD.xml`/JPG/PNG）；单文件 ≤20MB（流式计数超限即中止）、每次 1~10 个；文件名清洗且对象键为 `contracts/{yyyy}/{mm}/{uuid}`。
- **导出防公式注入**：openpyxl 单元格以 `= + - @` 等开头时前置 `'`。
