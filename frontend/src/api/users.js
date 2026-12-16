import http from './request'

export function listUsers(params) {
  return http.get('/users', { params })
}

export function createUser(payload) {
  return http.post('/users', payload)
}

export function updateUser(id, payload) {
  return http.put(`/users/${id}`, payload)
}

export function approveUser(id, payload) {
  return http.post(`/users/${id}/approve`, payload)
}

export function resetPassword(id, payload) {
  return http.post(`/users/${id}/reset-password`, payload)
}
