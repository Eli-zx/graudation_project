# 时间与时区约定

- **存储**：数据库 `DATETIME` 统一存 UTC，并通过 `utcnow()` 去掉微秒（见 [db-and-test-env.md](db-and-test-env.md)）。
- **接口**：输出 ISO 8601 UTC 字符串带 `Z`（`schemas/common.py::iso_utc`）；前端日期筛选传 ISO UTC 到后端，后端对 `date_from/date_to` 等日期型参数按整日边界处理（`domain/filters.py`）。
- **展示**：前端统一用 dayjs 按浏览器本地时区格式化（`utils/formatting.js::formatDateTime/formatDate`）；Vitest 配置 `TZ=Asia/Shanghai` 保证断言稳定。
- **统计月份**：看板月度趋势按 UTC 月份窗口（`months=1..36`）计算并补齐缺失月份为 0；前端下钻用 `utils/drilldown.js::monthRangeToIso` 生成该月 UTC 首尾时刻（`YYYY-MM-01T00:00:00.000Z` ~ 月末 `23:59:59.999Z`）。
- **Excel 导出**：时间列按 UTC+8 格式化（`infrastructure/export/excel.py::format_utc8`），与国内业务习惯一致。
- **审计/状态日志**：显示时由前端转为本地时间；loguru 日志按本地时间。
