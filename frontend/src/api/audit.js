import http from './request'

export function listAuditLogs(params) {
  return http.get('/audit-logs', { params })
}
