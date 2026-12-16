# Tasks: 演示数据种子（12,000 份真实感合同档案）

> 依据：`.claude/specs/demo-data-seeding/spec.md`（已完成）。执行约定同主 Spec：一次一个任务，逐点汇报确认。

- [x] T27-1：公开数据快照与来源说明 | 依赖：无 | 文件：`backend/app/demo_data/person_names.txt`（~8,000 个公开中文姓名抽样）、`company_names.txt`（~600 个公开上市公司简称清理后）、`area_codes.txt`（公开县级区划 6 位码）、`sample.ofd`（复制自 `tests/fixtures/sample.ofd`）、`SOURCE.md`（来源 URL、抓取日期、许可证、隐私声明） | 验收：文件行数/格式符合预期、无重复、无空行、无个人敏感信息；`SOURCE.md` 注明来源与许可

- [x] T27-2：纯数据生成器 | 依赖：T27-1 | 文件：`backend/app/domain/demo_generator.py`（`DemoDataset`、`generate_dataset(archives_target, seed, now, sources) -> DemoDataset`；身份证 ISO 7064 校验位、统一社会信用代码 GB 32100 校验位、保单号/客户/档案/状态时间线/审计计划生成，状态流转调用 `status_machine.transition()`）、`backend/tests/unit/test_demo_generator.py` | 验收：单元测试通过（确定性、证件校验、分布全覆盖、状态机合法性、原因必填、archived_at 不变式、时间不超 now、唯一性）

- [x] T27-3：文件内容生成 | 依赖：无 | 文件：`backend/app/infrastructure/demo/files.py`（`render_pdf/render_image/load_sample_ofd`、`generate_file_bytes(file_ext, context) -> bytes`）、`backend/pyproject.toml`（显式声明 reportlab、pillow）、`backend/tests/unit/test_demo_files.py` | 验收：各格式字节通过 `detect_file_type` 校验、大小合理、OFD 与样例一致；单元测试通过

- [x] T27-4：demo_seed CLI 编排 | 依赖：T27-1、T27-2、T27-3 | 文件：`backend/app/demo_seed.py`（CLI 参数 `--archives/--seed/--reset`、production 保护、幂等保护、演示用户/险种 get-or-create、客户证件加密/摘要/脱敏、并发上传 MinIO、分块批量写库、单事务提交与失败补偿、摘要输出）、`backend/tests/integration/test_demo_seed.py` | 验收：小样本集成测试通过（数量、外键、加密摘要、对象数、幂等拒绝、reset、production 拒绝、密码环境变量）

- [x] T27-5：开发库全量执行与验证 | 依赖：T27-4 | 文件：开发库 `insurance_archive` 与 MinIO 数据（不改仓库代码，仅记录到 `log.md`） | 验收：`cd backend && uv run python -m app.demo_seed --archives 12000` 成功；SQL 统计档案 ≥ 12,001 且各维度覆盖；MinIO 对象数一致；启动前后端浏览器验证列表/筛选/统计 4 图/审计/用户/险种/预览与下载，无控制台错误

- [x] T27-6：文档同步与提交 | 依赖：T27-5 | 文件：`README.md`（演示数据章节）、`.claude/specs/demo-data-seeding/log.md`、`task.md` 勾选、`.claude/knowledge/`（如有必要）、`log.md` 对应条目 | 验收：后端全量 `pytest` / `ruff` / `mypy`、前端 `npm test -- --run` / `lint` / `build` 真实输出通过；提交 `T27` 并打标签 `T27`（提交/推送前告知用户）
