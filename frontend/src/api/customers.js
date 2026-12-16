import http from './request'

export function searchCustomers(params) {
  return http.get('/customers/search', { params, silent: true })
}
