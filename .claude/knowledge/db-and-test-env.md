# 数据库约定与测试环境踩坑

- **时间截断**：MySQL `DATETIME` 默认不存微秒，Python `datetime.now(UTC)` 带微秒会导致写入后读回不相等（测试断言失败、审计时间漂移）。统一使用 `infrastructure/db/base.py::utcnow()`，并强制 `microsecond=0`。
- **Alembic downgrade**：MySQL 不允许先删外键依赖的索引（错误 1553）。`0001_initial.py` 的 `downgrade()` 简化为按子表→父表顺序直接 `DROP TABLE`（索引随表删除）。
- **测试库隔离**：集成测试通过环境变量把 `DATABASE_URL` 切到 `insurance_archive_test`（由 compose 的 `mysql-init` 创建）；会话级执行 `alembic upgrade head`，每个用例前 `SET FOREIGN_KEY_CHECKS=0` 后 TRUNCATE 11 张业务表。集成测试 conftest 调用 `get_settings.cache_clear()`，避免缓存了开发库配置。
- **异步引擎与事件循环**：SQLAlchemy 异步引擎/连接池绑定事件循环，跨 pytest 用例的新事件循环会报错。`infrastructure/db/session.py` 改为按 URL 懒加载引擎（`get_engine`/`get_sessionmaker`/`dispose_engine`），集成测试 autouse fixture 每用例结束 `dispose_engine()`。
- **仓储测试替身**：`backend/tests/fakes.py` 提供 `FakeSession`、`InMemory*Repository`、`FakeStorage`（记录 `removed_keys`、可注入 `fail_upload_on_call` / `fail_remove`），单元测试不碰真实 IO/框架。
- **asyncmy 2061**：见 [local-env-and-mirrors.md](local-env-and-mirrors.md)。
- **失败回滚**：`get_db` 依赖在 `finally` 中 rollback；事务提交在应用层 services 内完成。
