import { ARCHIVE_STATUS, DEFAULT_PAGE_SIZE } from '@/utils/constants'

const ALLOWED_SORT_FIELDS = ['registered_at', 'archived_at']

export function createDefaultFilters() {
  return {
    policy_number: '',
    policy_number_mode: 'exact',
    contract_name: '',
    product_id: null,
    policyholder_name: '',
    insured_name: '',
    id_number: '',
    status: [],
    registered_by: null,
    registeredRange: null,
    archivedRange: null,
  }
}

function firstValue(value) {
  return Array.isArray(value) ? value[0] : value
}

function parsePositiveInt(value) {
  const raw = firstValue(value)
  if (raw === undefined || raw === null || raw === '') return null
  const number = Number(raw)
  return Number.isInteger(number) && number > 0 ? number : null
}

function parseDate(value) {
  const raw = firstValue(value)
  if (!raw) return null
  const parsed = new Date(raw)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

function parseRange(fromValue, toValue) {
  const from = parseDate(fromValue)
  const to = parseDate(toValue)
  if (!from || !to) return null
  return [from, to]
}

export function queryToFilters(query = {}) {
  const filters = createDefaultFilters()
  const policyNumber = firstValue(query.policy_number)
  if (typeof policyNumber === 'string' && policyNumber.trim()) {
    filters.policy_number = policyNumber.trim()
  }
  const mode = firstValue(query.policy_number_mode)
  if (mode === 'fuzzy' || mode === 'exact') {
    filters.policy_number_mode = mode
  }
  for (const field of ['contract_name', 'policyholder_name', 'insured_name', 'id_number']) {
    const value = firstValue(query[field])
    if (typeof value === 'string' && value.trim()) {
      filters[field] = value.trim()
    }
  }
  filters.product_id = parsePositiveInt(query.product_id)
  filters.registered_by = parsePositiveInt(query.registered_by)
  const statusRaw = firstValue(query.status)
  if (typeof statusRaw === 'string' && statusRaw.trim()) {
    filters.status = statusRaw
      .split(',')
      .map((item) => item.trim())
      .filter((item) => Object.prototype.hasOwnProperty.call(ARCHIVE_STATUS, item))
  }
  filters.registeredRange = parseRange(query.registered_from, query.registered_to)
  filters.archivedRange = parseRange(query.archived_from, query.archived_to)
  return filters
}

export function filtersToQuery(filters) {
  const query = {}
  const policyNumber = (filters.policy_number || '').trim()
  if (policyNumber) {
    query.policy_number = policyNumber
    if (filters.policy_number_mode === 'fuzzy') {
      query.policy_number_mode = 'fuzzy'
    }
  }
  for (const field of ['contract_name', 'policyholder_name', 'insured_name', 'id_number']) {
    const value = (filters[field] || '').trim()
    if (value) query[field] = value
  }
  if (filters.product_id !== null && filters.product_id !== undefined) {
    query.product_id = String(filters.product_id)
  }
  if (filters.registered_by !== null && filters.registered_by !== undefined) {
    query.registered_by = String(filters.registered_by)
  }
  if (Array.isArray(filters.status) && filters.status.length > 0) {
    query.status = filters.status.join(',')
  }
  if (Array.isArray(filters.registeredRange) && filters.registeredRange.length === 2) {
    query.registered_from = new Date(filters.registeredRange[0]).toISOString()
    query.registered_to = new Date(filters.registeredRange[1]).toISOString()
  }
  if (Array.isArray(filters.archivedRange) && filters.archivedRange.length === 2) {
    query.archived_from = new Date(filters.archivedRange[0]).toISOString()
    query.archived_to = new Date(filters.archivedRange[1]).toISOString()
  }
  return query
}

export function queryToPagination(query = {}) {
  const page = parsePositiveInt(query.page) || 1
  const sizeRaw = parsePositiveInt(query.page_size)
  const pageSize =
    sizeRaw && sizeRaw <= 100 ? sizeRaw : DEFAULT_PAGE_SIZE
  const sortByRaw = firstValue(query.sort_by)
  const sortBy = ALLOWED_SORT_FIELDS.includes(sortByRaw) ? sortByRaw : 'registered_at'
  const sortOrderRaw = firstValue(query.sort_order)
  const sortOrder = sortOrderRaw === 'asc' ? 'asc' : 'desc'
  return { page, pageSize, sortBy, sortOrder }
}

export function buildRouteQuery(filters, pagination) {
  const query = filtersToQuery(filters)
  const { page, pageSize, sortBy, sortOrder } = pagination
  if (page && page > 1) query.page = String(page)
  if (pageSize && pageSize !== DEFAULT_PAGE_SIZE) query.page_size = String(pageSize)
  if (sortBy !== 'registered_at' || sortOrder !== 'desc') {
    query.sort_by = sortBy
    if (sortOrder) query.sort_order = sortOrder
  }
  return query
}

export function buildListParams(filters, pagination) {
  const { page, pageSize, sortBy, sortOrder } = pagination
  return {
    ...filtersToQuery(filters),
    page,
    page_size: pageSize,
    sort_by: sortBy,
    sort_order: sortOrder,
  }
}
