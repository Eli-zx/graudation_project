# 演示数据种子（T27）关键约定与踩坑

- **三层结构**：`app/domain/demo_generator.py`（纯确定性生成，无 IO）→ `app/infrastructure/demo/files.py`（真实文件字节）→ `app/demo_seed.py`（CLI 编排/写库/上传）。公开数据快照在 `app/demo_data/`（附 `SOURCE.md`），测试不联网。
- **隐私边界**：只用公开非敏感数据外壳（公开中文姓名、公开县级区划码、公开上市公司简称、通用险种名）；身份证/统一社会信用代码按国标校验位合成（ISO 7064 / GB 32100），手机号用示例号段 `1380000xxxx`；不使用真实个人证件号/手机号/住址。
- **「各种都要有」的覆盖口径**：4 状态 / 4 类别 / 5 格式 / 4 证件类型 / 10 险种 / 用户三态 / 24 个月每月至少 1 条 / 9 类审计动作（含 `archive_update`：带备注且发生过后续流转的档案）/ 多种合法状态流转路径；时间线必须经 `status_machine.transition()` 校验，`archived_at` 只在已归档非空；客户创建时间不晚于引用它的保单时间；所有时间不晚于运行时刻（月初/凌晨运行有安全回退窗口）。
- **CLI 约定**：`python -m app.demo_seed --archives 12000 [--seed N] [--reset]`。默认追加；已有演示用户登记过保单/档案即拒绝（`DUPLICATE_RESOURCE`，与运行时间/`--archives` 无关）；所有前置校验（`DEMO_USER_PASSWORD` 策略、预置角色、管理员）在重置前完成；`--reset` 先打印待清理行数，只清业务表与数据库记录对应的 MinIO 原件/OFD 预览缓存，保留用户/角色/权限/险种，`ENVIRONMENT=production` 拒绝；演示用户密码取 `DEMO_USER_PASSWORD` 或随机且不打印，全部 `must_change_password=True`。
- **一致性**：先写 MinIO（批量 64、信号量 8 并发上传临时文件）再单事务批量写库；失败时不取消在途上传，改为等待本批结束后按「所有尝试过的对象键」统一补偿删除（避免取消导致在途成功对象漏删）；写库失败同样补偿已上传对象；测试用 FakeStorage 覆盖两种失败路径。PDF 引用 CID 字体 STSong-Light（不嵌入字库）。
- **实际体量/耗时**：12,000 份档案 ≈ 121MB（图片 640×480 占大头）、耗时约 176s；生成器本身 0.5s。合成号码（合法校验位身份证/USCC、示例号段手机号）可能与真实号码偶然相同，文档已注明未采集且不对应真实主体。
- **环境坑**：Vite 旧 node 进程可能残留占用 5173 并返回 500（`netstat -ano | grep 5173` + `taskkill //PID <pid> //T //F`）；运行 dev server 生成的 `frontend/.vite` 需在 `eslint.config.js` ignores 中排除，否则 lint 误报；`pyproject.toml` 增加已安装直接依赖后需 `uv lock --offline` 同步；`user_roles` 计数包含 seed 创建的管理员。
