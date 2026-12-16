# 异步链路、阻塞库与 easyofd 踩坑

- 后端全链路异步（FastAPI + `AsyncSession` + asyncmy）。**阻塞型库一律经 `anyio.to_thread.run_sync` 丢线程池**：bcrypt 哈希/校验、MinIO SDK、easyofd 转换、openpyxl 导出。禁止在协程内直接调用同步库。
- **easyofd 会污染工作目录**：转换失败/调用时会在当前工作目录生成 `test` 目录、`{pid}_{uuid}.ofd` 子目录或临时文件。已把相关模式加入 `.gitignore`；测试中必须 `monkeypatch.chdir(tmp_path)` 或把临时目录设为 cwd，避免脏文件被误提交（T14 曾误提交后清理）。
- **easyofd 并发限流**：`EasyOfdConverter` 用 `asyncio.Semaphore(2)` 限制同时转换数防内存峰值，但 Semaphore 绑定事件循环，测试中每个用例新建事件循环会报错；改为按事件循环缓存（`WeakKeyDictionary[AbstractEventLoop, Semaphore]`）获取信号量。
- **OFD 预览失败语义**：转换失败抛出领域错误 `OFD_PREVIEW_FAILED`（422），不写缓存；前端降级为「下载原文件」。转换成功按原件 SHA-256 缓存到 `previews/{sha256}.pdf`，二次预览命中缓存不再转换。
- **测试样例**：`backend/tests/fixtures/sample.ofd` 在临时 cwd 生成，避免依赖外部下载的样例文件；真实 easyofd 冒烟测试在 `tests/integration/test_ofd_converter_real.py`。
