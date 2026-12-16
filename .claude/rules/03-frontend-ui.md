# 前端与界面规范

- 技术栈：Vue 3（Composition API，单文件组件，JavaScript）+ Vite + Element Plus + Axios + Vue Router + Pinia + ECharts。
- 界面设计参考：How to turn your AI into a world-class designer（https://www.bestblogs.dev/article/fc0336c115 ，原文 https://www.lennysnewsletter.com/p/how-to-turn-your-ai-into-a-world）。管理后台风格：信息层级清晰、色彩克制、留白充分、筛选区与表格布局统一，避免视觉堆砌。
- 路由守卫校验登录态与权限点；菜单按当前用户权限点动态生成；无权限页面跳转 403。
- Axios 统一封装：请求头附带 JWT，401 跳登录，错误统一提示。
- 列表页统一结构：筛选区 + 操作栏 + 表格 + 分页；删除、状态变更等操作需二次确认。
- 统计页用 ECharts，图表颜色与布局保持全站一致。
- 前端测试：Vitest（`npm test`），lint：ESLint（`npm run lint`），构建：`npm run build`。
