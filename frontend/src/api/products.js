import http from './request'

export function listProducts(includeDisabled = false) {
  return http.get('/products', {
    params: includeDisabled ? { include_disabled: true } : {},
  })
}

export function createProduct(payload) {
  return http.post('/products', payload)
}

export function updateProduct(id, payload) {
  return http.put(`/products/${id}`, payload)
}

export function updateProductStatus(id, status) {
  return http.patch(`/products/${id}/status`, { status })
}
