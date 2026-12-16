# 编码与工程规范

- 错误模型：`DomainError`（业务规则/权限/状态非法，映射 4xx）与基础设施错误分开；禁止吞异常、禁止空 `except`；全局异常处理器统一输出 `{code, message, request_id}`，不向客户端暴露堆栈。
- 日志：loguru 控制台 + `logs/app.log` 轮转文件双输出；每条绑定 `request_id`；关键链路记录输入摘要、耗时、结果、失败原因；禁止打印密码、Token、密钥、合同敏感原文。
- 测试：pytest；单元测试不碰 IO/框架，仓储与 Storage 用 Fake；集成测试连测试用 MySQL 容器与 MinIO（或隔离桶），与单元测试分目录/标记；外部依赖不连真实线上服务；bug 修复先写回归测试。
- 数据库：表结构变更一律通过 Alembic 迁移，不手改库。
- 接口契约：前后端接口以 FastAPI OpenAPI 为准，前端 `src/api` 集中封装，不在组件里散落请求。
- Git：不主动 commit/push；默认分支提交前先建分支。
- 命令：见 CLAUDE.md 第 0 节；执行结果必须引用真实输出，禁止编造。
