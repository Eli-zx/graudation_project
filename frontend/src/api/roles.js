import http from './request'

export function listRoles() {
  return http.get('/roles')
}

export function updateRolePermissions(id, payload) {
  return http.put(`/roles/${id}/permissions`, payload)
}
