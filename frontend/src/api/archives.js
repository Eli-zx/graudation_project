import http from './request'

export function listArchives(params) {
  return http.get('/archives', { params })
}

export function listRegistrars() {
  return http.get('/archives/registrars')
}

export function getArchive(id) {
  return http.get(`/archives/${id}`)
}

export function updateArchive(id, payload) {
  return http.patch(`/archives/${id}`, payload)
}

export function deleteArchive(id) {
  return http.delete(`/archives/${id}`)
}

export function changeStatus(id, payload) {
  return http.post(`/archives/${id}/status`, payload)
}

export function previewArchive(id) {
  return http.get(`/archives/${id}/preview`, {
    responseType: 'blob',
    timeout: 60000,
  })
}

export function downloadArchive(id) {
  return http.get(`/archives/${id}/download`, {
    responseType: 'blob',
    timeout: 60000,
  })
}
