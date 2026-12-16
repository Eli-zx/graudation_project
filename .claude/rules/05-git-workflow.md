# Git 工作流

- 远程：`origin` = https://github.com/Eli-zx/graudation_project.git
- 分支：`main` 保持已确认/可运行状态；日常任务在 `dev` 分支提交；每个阶段（A/B/C）完成后把 `dev` 合并回 `main`。
- **每个任务一个独立提交**，提交信息格式：`T<n>: <任务简述>`（如 `T1: 工程脚手架与中间件编排`）。
- **每个任务完成后打附注标签 `T<n>`**（如 `T1`、`T2`…）；回滚到任意任务的某个阶段：`git checkout T<n>`（查看/基于该点新建分支）或 `git revert <commit>`。
- 阶段完成时打阶段标签 `stage-a`、`stage-b`、`stage-c`。
- 不提交密钥、`.env`、`.claude/settings.local.json`（含本地 Token）、日志与构建产物；每次提交前先看 `git status`。
- 推送：任务提交并打标签后推送 `dev` 与标签（`git push origin dev --tags`）；阶段合并后推送 `main`。
