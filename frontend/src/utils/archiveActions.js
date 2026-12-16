// 状态按钮配置 -> 后端 /archives/{id}/status 请求体（只发送动作枚举值与可选原因）
export function buildStatusPayload(actionConfig, reason) {
  const payload = { action: actionConfig?.action }
  const trimmed = typeof reason === 'string' ? reason.trim() : ''
  if (trimmed) {
    payload.reason = trimmed
  }
  return payload
}
