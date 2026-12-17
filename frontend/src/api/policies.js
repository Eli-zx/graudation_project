import http from './request'

export function listPolicies(params) {
  return http.get('/policies', { params })
}

export function lookupPolicy(policyNumber) {
  return http.get('/policies/lookup', {
    params: { policy_number: policyNumber },
    silent: true,
  })
}

export function registerPolicy(payload) {
  return http.post('/policies/register', payload, { silent: true })
}

export function getPolicy(id) {
  return http.get(`/policies/${id}`)
}

export function updatePolicy(id, payload) {
  return http.patch(`/policies/${id}`, payload)
}

export function uploadArchives(policyId, formData) {
  return http.post(`/policies/${policyId}/archives`, formData, {
    timeout: 60000,
    silent: true,
  })
}
