import http from './request'

export function register(payload) {
  return http.post('/auth/register', payload, { silent: true })
}

export function login(payload) {
  return http.post('/auth/login', payload, { skipAuthRedirect: true, silent: true })
}

export function getMe() {
  return http.get('/auth/me')
}

export function changePassword(payload) {
  return http.put('/auth/password', payload, { silent: true })
}
