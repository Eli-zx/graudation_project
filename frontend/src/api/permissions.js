import http from './request'

export function listPermissions() {
  return http.get('/permissions')
}
