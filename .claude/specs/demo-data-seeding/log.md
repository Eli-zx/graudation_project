# Log: 演示数据种子（T27）

> 记录 T27 各任务执行结果、真实数据与踩坑。

## T27-1 公开数据快照与来源说明

- 快照目录 `backend/app/demo_data/`：
  - `person_names.txt`：8,000 个公开中文姓名（`wainshine/Chinese-Names-Corpus`，Apache-2.0，`Chinese_Names_Corpus（120W）.txt`；原始 1,144,226 条合法 2~4 字姓名中按 seed=20261217 抽样；下载完整 12MB 语料时 raw.githubusercontent 限速，改用 jsdelivr CDN 成功）。
  - `company_names.txt`：600 个 A 股上市公司简称（东方财富公开行情接口 `push2.eastmoney.com/api/qt/clist/get` 快照；`pz` 参数单页上限 100，抓 6 页后清洗 `*ST/ST/XD/XR/DR/N/C` 前缀与 `-U/-W/-WD` 后缀；后续高并发抓取时东方财富 TLS 偶发 `schannel` 中断，未继续抓取，600 条已足够企业客户使用）。
  - `area_codes.txt`：2,978 个县级 6 位行政区划码（`modood/Administrative-divisions-of-China`，WTFPL，`dist/areas.json`）。
  - `sample.ofd`：本项目 `tests/fixtures/sample.ofd` 副本（5,997B，可被 easyofd 正常转 PDF）。
  - `SOURCE.md`：来源 URL、抓取日期 2026-12-17、许可证与隐私声明。
- 本机系统 Python 3.13 损坏，数据整理脚本统一用 `backend/.venv/Scripts/python.exe` 执行。

## T27-2 纯数据生成器

- `backend/app/domain/demo_generator.py`：无 IO/框架依赖；输入公开快照 + `now`，输出不可变 dataclass 数据集（用户规格/客户/保单/档案/状态日志/审计条目）。
- 关键实现：身份证 ISO 7064 MOD 11-2、统一社会信用代码 GB 32100 校验位（已用公开标准样例 `11010519491231002X`、`91350100M000100Y43` 验证）；手机号使用示例号段 `1380000xxxx`、企业座机 `010-xxxxxxxx` 格式；状态时间线全部经 `status_machine.transition()` 校验；24 个月窗口（0=当前月…23=最早月）每月至少 1 份档案；登记时间按 UTC+8 工作时间生成后转 UTC naive 存储。
- 生成器只输出合成证件号明文与 ref（供 CLI 加密/映射），不对外打印。
- 踩坑：测试比较生成器输出的 naive UTC 时间与带时区的 `_NOW` 报 `TypeError`，统一使用 `_NOW_NAIVE`；ruff 对 `zip()` 要求显式 `strict=`；公司名池耗尽后回退 `{随机公司名}分公司`，人名允许重名（现实常见，由证件号保证唯一）。
- 验收：`tests/unit/test_demo_generator.py` 10 passed；`ruff`/`mypy` 通过；12,000 目标生成 0.5s（客户 4,757 / 保单 5,594 / 档案 12,000 / 审计 40,928，后因 seed 相同但代码细节微调最终落库为客户 4,717 等）。

## T27-3 文件内容生成

- `backend/app/infrastructure/demo/files.py`：PDF 用 reportlab 内置 CID 中文字体 `STSong-Light`（不嵌入字体、约 3KB）；图片用 Pillow 640×480（优先系统中文 TrueType 字体 `msyh.ttc` 等，无中文字体降级英文占位）；OFD 复用 `app/demo_data/sample.ofd` 字节。
- 依赖：`pyproject.toml` 显式加入 `reportlab>=4`、`pillow>=10`（原已作为 easyofd 传递依赖安装；`uv lock --offline` 更新 lockfile，仅新增 4 行）；许可证为 reportlab BSD、Pillow MIT-CMU，无新增下载与已知风险。
- 踩坑：单页 CJK CID 字体 PDF 仅约 3KB 且 reportlab 首调注册字体有全局状态，已用锁保证幂等；图片文件明显大于 PDF（JPG≈32KB、PNG≈26KB），实际 12,001 份档案总大小约 **121.4 MB**（高于 Spec 预估的 30~60MB，本地 MinIO 可接受）。
- 验收：`tests/unit/test_demo_files.py` 12 passed（各格式魔数、Pillow 解码、OFD 一致、`detect_file_type` 校验、不同上下文内容不同、未知格式拒绝）；`ruff`/`mypy` 通过。

## T27-4 demo_seed CLI 编排

- `backend/app/demo_seed.py`：`python -m app.demo_seed --archives N --seed N --reset`；默认追加、相同 seed 首/末保单号存在即拒绝（`DUPLICATE_RESOURCE`）；`--reset` 仅清理业务表及档案关联 MinIO 对象（保留用户/角色/权限/险种），production 拒绝；前置校验预置角色与管理员；演示用户 get-or-create（`DEMO_USER_PASSWORD` 校验策略或随机密码不打印，`must_change_password=True`，created_at 设为最早活动前 30 天）；补充 5 个险种；文件按 64 个一批生成到临时目录，`anyio` 任务组 + 信号量 8 并发上传，失败即取消并补偿删除已上传对象，临时文件必清理；客户证件号 Fernet 加密 + HMAC 摘要；审计 ref 映射为真实 DB ID 且 detail 与既有服务对齐；分块 1000 条 `insert().executemany` + 单事务提交，DB 失败同样补偿 MinIO 对象。
- 踩坑：集成测试里 `user_roles` 计数需包含 seed 创建的管理员角色（13 而非 12）；`format_report` 输出「客户: x / 保单: y / 档案: 60」断言需匹配实际格式；测试中 monkeypatch `_write_dataset` 验证 DB 失败补偿路径。
- 验收：`tests/integration/test_demo_seed.py` 9 passed（真实测试库 + FakeStorage，小样本 24~60 份）；`ruff check .` All checks passed；`mypy app` 84 files 无问题。

## T27-5 开发库全量执行与验证

- 执行 `cd backend && uv run python -m app.demo_seed --archives 12000`（追加模式，保留原联调档案 1 份）：耗时 **176.2s**；用户新增 12、险种新增 5；客户 4,717 / 保单 5,594 / 档案 12,000；状态 待归档 662 / 待补正 818 / 已归档 9,254 / 已作废 1,266；状态日志 32,423 / 审计 41,089 / MinIO 对象 12,000。
- SQL 全量核验（含原有 1 条）：档案 12,001、保单 5,595、客户 4,719、状态日志 32,426、审计 41,098、用户 13（active 11 / pending 1 / disabled 1）、险种 10；类别/格式/证件类型/10 个险种/24 个月（2025-01 ~ 2026-12）全部覆盖；`archived_at` 不变式 12,001 条全部正确；需原因动作原因为空 0 条。档案文件总大小 121.4 MB；MinIO `contracts/` 对象 12,001 个。
- 浏览器/接口验证（Vite 5173 + uvicorn 8000）：
  - 踩坑：首次启动 Vite 报 `Port 5173 is in use` 自动改用 5174，而 5173 上残留的是上一轮停止任务后未被杀掉的旧 node 进程（返回 500），`taskkill /PID <pid> /T /F` 清掉旧进程后重启 5173 正常；后续 TaskStop 后也要检查 netstat 清理残留子进程。
  - 档案列表 Total 12,001；筛选 `status=archived&policy_number=MED（模糊）` 命中 2,076。
  - 统计看板 4 张图渲染正常，卡片 663 / 818 / 9,254 / 1,266 与库一致。
  - 导出：无筛选 422 `EXPORT_TOO_LARGE`（前端提示「导出明细超过上限，请缩小筛选范围」）；按保单号筛选 200 返回 xlsx 5,345B。
  - 预览/下载抽查：id=2 pdf 3,060B；id=5 ofd 转换后 pdf 6,412B（并在 MinIO 生成 1 个 `previews/` 缓存对象）；id=9/40 jpg、id=31 png 返回对应图片类型；下载带中文文件名；详情页 OFD 预览弹窗加载 blob PDF 正常。
  - 用户管理 13 人、险种字典 10 个、审计日志 41,106 条（含本次验证产生的审计）；控制台 0 error（422 导出请求失败记录为浏览器网络错误属预期）。
- 联调环境备注：演示用户密码为随机生成未打印，如需以其登录可由 admin 在用户管理重置；开发库现有 12,001 份档案。

## T27-6 文档同步与提交

- 更新 `README.md` 增加「演示数据」章节（命令、默认规模、`--seed/--reset` 与生产保护、演示用户密码说明、公开来源与隐私声明、导出上限提示）；`SOURCE.md` 已随 T27-1 同步（补充 `-UW` 后缀清洗说明与合成号码偶然碰撞说明）。
- `.claude/knowledge/demo-data-seeding.md` 归档关键约定与踩坑，`INDEX.md` 增加索引行。
- 最终门禁（整改后重跑，真实输出）：
  - 后端 `uv run ruff check .` → `All checks passed!`
  - 后端 `uv run mypy app` → `Success: no issues found in 84 source files`
  - 后端 `uv run pytest --cov=app.domain --cov=app.services --cov-fail-under=80 --cov-report=term-missing -q` → `457 passed`，覆盖率 `96.41%`（门槛 80%）
  - 前端 `npm test -- --run` → `15 passed (15)` 文件、`93 passed (93)` 用例；`npm run lint` 无错误无警告；`npm run build` → `✓ built in 13.20s`
  - 踩坑：运行 Vite dev server 后生成 `frontend/.vite/deps` 预构建缓存（虽已被 `.gitignore` 忽略，但 ESLint 仍会扫描导致 1,443 条误报）；在 `frontend/eslint.config.js` 的 ignores 中加入 `.vite/**`、`**/.vite/**` 后 lint 恢复 0 错误 0 警告。
- 只读子代理两阶段审查整改：
  - `--reset` 原先在校验角色/管理员/密码前就清库：新增 `_validate_prerequisites` 在任何破坏性操作前完成校验，并新增集成测试验证非法密码/缺 seed 时不会删除数据；
  - 幂等保护改为「已有演示用户登记过保单/档案即拒绝」，不再依赖首末保单号/运行时间/`--archives`；集成测试用不同 `--archives` 与下个月时间验证仍被拒绝；
  - 并发上传失败改为不取消在途任务、等待本批结束后按所有已尝试对象键统一补偿，避免取消导致在途成功对象漏删；
  - 生成器补 `archive_update` 审计（第 9 类动作）、`login_failure` 对已知用户写 `resource_id=用户ID`、客户仅复用 `created_at <= 保单创建时间` 的对象、月初/凌晨窗口回退到 `now` 前安全窗口（补边界单测）；
  - `--reset` 额外清理 OFD 预览缓存键 `previews/{sha256}.pdf`、重置前打印待清理行数、report 增加 `reset_objects_removed`；CLI 捕获 `InfrastructureError` 与未预期异常输出友好错误；
  - `company_names.txt` 清除残留 `-UW` 后缀（仍 600 条唯一）；PDF 文档口径改为「引用 CID 字体不嵌入」；Spec 状态分布/险种期限/时间窗口/隐私碰撞说明与实现同步；
  - 集成测试补审计映射（policy_register / archive_update / login_failure）、前置校验与重置保护等用例。
- 提交 `T27: 演示数据种子（12,000 份真实感合同档案）` 并打附注标签 `T27`。
- 用户确认后执行 `cd backend && uv run python -m app.demo_seed --archives 12000 --reset` 重建开发库（耗时 195.9s）：
  - 清理前输出：`archive_status_logs 32426、audit_logs 41106、contract_archives 12001、policies 5595、customers 4719`；共删除 MinIO 对象 12,002 个（12,001 原件 + 1 个 OFD 预览缓存）。
  - 重建结果：用户复用 12、险种已存在 10；客户 4,744 / 保单 5,594 / 档案 12,000；状态 待归档 698 / 待补正 819 / 已归档 9,294 / 已作废 1,189；状态日志 32,307；审计日志 42,345；MinIO `contracts/` 12,000 个、`previews/` 0 个。
  - 核验：审计动作 9 类全部存在（archive_update 1,372、archive_status 20,307、archive_upload 12,000、policy_register 5,594、file_preview 1,200、login_success 1,200、file_download 600、login_failure 60、stats_export 12）；24 个月（2025-01 ~ 2026-12）；`archived_at` 不变式异常 0；原因必填异常 0；客户创建时间晚于保单 0；未来时间 0。原 T26 联调档案已随重置清除。
