import http from './request'

export function listProducts(includeDisabled = false) {
  return http.get('/products', {
    params: includeDisabled ? { include_disabled: true } : {},
  })
}
