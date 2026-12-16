# Knowledge 索引

> 只存业务/实现里最要命、最难从代码直接看出的结论；命中关键词再展开对应条目。

- 本地环境、镜像、依赖安装、uv 超时、Docker minio 拉取、asyncmy 2061 | 本机要绕开阿里云 PyPI 源与 Docker 镜像 403，DATABASE_URL 必须带 `allow_public_key_retrieval=true` | [详情](local-env-and-mirrors.md)
- 异步、阻塞调用、线程池、anyio、easyofd、OFD 转换、信号量 | bcrypt/MinIO/easyofd/openpyxl 一律 `anyio.to_thread.run_sync`；easyofd 会在 cwd 落垃圾文件且转换并发必须逐事件循环限流 | [详情](async-and-easyofd.md)
- MySQL、DATETIME、微秒、Alembic downgrade、集成测试、引擎事件循环、get_settings 缓存 | DATETIME 会截断微秒（统一 `utcnow()` 微秒=0）；迁移 downgrade 直接 DROP TABLE；测试库靠环境变量切换并逐用例 TRUNCATE | [详情](db-and-test-env.md)
- RBAC、权限即时生效、423 强制改密、admin 角色、最后一个管理员、证件号加密、脱敏、审计 | 每个请求重查 DB 权限点；423 门禁只放行白名单接口；admin 角色不可编辑；证件号 Fernet + HMAC 摘要 + 脱敏列 | [详情](security-and-rbac.md)
- 时区、UTC、ISO Z、统计月份、导出 UTC+8、vitest TZ | 存 UTC 输出 ISO Z，界面与 Excel 导出按 UTC+8 展示，统计月份按 UTC 月窗口补零 | [详情](time-and-timezone.md)
- MinIO 补偿、全成全败、删除顺序、storage_cleanup_failed、行锁、FOR UPDATE、状态机 | 上传先写 MinIO 后写 DB，DB 失败补偿删对象；删除先删 DB 再删 MinIO，失败记审计标记；状态流转用行锁防并发 | [详情](storage-and-consistency.md)
- 前端坑、ArchiveDetail 状态按钮、payload、jsdom Blob、el-dialog、favicon、Vitest | 状态按钮配置对象不能整体当 action 提交（曾致 400）；jsdom 无 Blob.text 用 FileReader；对话框内容需 nextTick | [详情](frontend-pitfalls.md)
- 演示数据、demo_seed、公开数据、合成证件号、MinIO 补偿、12000 档案 | 公开数据快照 + 合成敏感字段；确定性生成经状态机校验；先传 MinIO 后单事务批量写库，失败补偿；--reset 保留用户/险种且生产禁用 | [详情](demo-data-seeding.md)
