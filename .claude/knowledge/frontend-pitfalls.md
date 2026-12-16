# 前端联调与测试踩坑

- **状态按钮 payload 事故（T26 联调发现）**：`ArchiveDetail.vue` 原先把 `ARCHIVE_STATUS_ACTIONS` 的动作配置对象直接当 `action` 字段提交（`{ action: actionConfig }`），后端返回 400 参数校验失败，状态无法流转。修复：抽出纯函数 `utils/archiveActions.js::buildStatusPayload(actionConfig, reason)`，取 `actionConfig?.action` 并 trim 可选 `reason`；新增回归测试 `utils/__tests__/archiveActions.spec.js`。教训：带 `{action,label,...}` 的配置对象不要直接透传成提交值。
- **jsdom 无 `Blob.text()`**：`api/request.js` 解析错误响应 blob 时在 jsdom 下 `blob.text()` 不可用，已加 FileReader 回退。
- **Element Plus `el-dialog`**：对话框内容在挂载后下一 tick 才渲染，组件测试 `mount` 后需 `await nextTick()` 再查找按钮/textarea。
- **anchor click 噪声**：下载/预览测试会真实触发 `HTMLAnchorElement.prototype.click`，jsdom 报未实现导航；测试中 spy 该方法。
- **favicon 404**：`index.html` 加入 `<link rel="icon" href="data:," />` 避免控制台 404。
- **路由守卫**：`Login.vue` 的 `redirect` 只接受以 `/` 开头且不以 `//` 开头的站内路径（防开放重定向）；强制改密拦截到 `/change-password`；无权限跳 `/403`。
- **筛选 URL 同步**：档案列表筛选条件通过 `views/archiveListQuery.js` 的纯函数与 URL query 互转（非法参数回退默认），支持下钻与刷新保持；纯函数直接单测。
- **Token**：localStorage 键 `ica_token`（`utils/constants.js::TOKEN_KEY`）；401 跳登录、423 跳改密由 `request.js` 注册的全局 handler 处理。
