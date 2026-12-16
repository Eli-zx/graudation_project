const MONTH_PATTERN = /^(\d{4})-(\d{2})$/

export function monthRangeToIso(month) {
  const match = MONTH_PATTERN.exec(String(month || ''))
  if (!match) {
    throw new Error('月份格式应为 YYYY-MM')
  }
  const year = Number(match[1])
  const monthNumber = Number(match[2])
  if (monthNumber < 1 || monthNumber > 12) {
    throw new Error('月份不合法')
  }
  const from = new Date(Date.UTC(year, monthNumber - 1, 1, 0, 0, 0, 0))
  const to = new Date(Date.UTC(year, monthNumber, 0, 23, 59, 59, 999))
  return { from: from.toISOString(), to: to.toISOString() }
}

export function buildStatusDrilldown(status) {
  return { path: '/archives', query: { status } }
}

export function buildProductDrilldown(productId) {
  return { path: '/archives', query: { product_id: String(productId) } }
}

export function buildRegistrarDrilldown(userId) {
  return { path: '/archives', query: { registered_by: String(userId) } }
}

export function buildMonthlyRegisteredDrilldown(month) {
  const range = monthRangeToIso(month)
  return {
    path: '/archives',
    query: {
      registered_from: range.from,
      registered_to: range.to,
    },
  }
}

export function buildMonthlyArchivedDrilldown(month) {
  const range = monthRangeToIso(month)
  return {
    path: '/archives',
    query: {
      status: 'archived',
      archived_from: range.from,
      archived_to: range.to,
    },
  }
}
