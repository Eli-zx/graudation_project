import http from './request'

export function getDashboard(params) {
  return http.get('/stats/dashboard', { params })
}

export function exportArchives(params) {
  return http.get('/stats/archives/export', {
    params,
    responseType: 'blob',
    timeout: 60000,
  })
}
