# 存储一致性与状态维护

- **多文件上传全成全败**：先逐个流式落临时文件并校验（魔数/大小/SHA-256），全部合法后上传 MinIO，再写 DB；若 DB 写入失败，补偿删除本次已上传对象（`FakeStorage.fail_upload_on_call` / 单元测试验证无残留）。数量、元数据不匹配在写库前拒绝。
- **删除顺序**：先删 DB 记录（事务提交），再删 MinIO 对象；删对象失败不回滚 DB，在审计详情中标记 `storage_cleanup_failed=true` 并记错误日志，由运维按审计清理孤儿对象。删除接口返回该标记，前端给出警告提示。
- **Concurrent 状态流转**：`change_status` 在事务内用 `get_for_update`（`SELECT ... FOR UPDATE`）锁定档案行，两个并发请求只有一个成功，另一个得到非法状态错误。
- **状态机**（`domain/status_machine.py`）：`pending_archive / pending_correction / archived / voided`；动作 `archive / return_correction / resubmit / return_to_pending / void / register`；`return_correction`、`return_to_pending`、`void` 必须填写非空原因（500 字以内）；`archived_at` 仅在状态为 `archived` 时非空，离开已归档即清空。已归档档案不可编辑或删除。
- **流转记录**：每次流转写 `archive_status_logs`（from/to/action/reason/operator/时间），详情页时间线读取该表；`audit_logs` 另行记录审计。
- **对象键**：`contracts/{yyyy}/{mm}/{uuid}`（原件）、`previews/{sha256}.pdf`（OFD 预览缓存）；不含原始文件名，防路径遍历。
