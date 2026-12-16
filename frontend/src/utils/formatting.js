import dayjs from 'dayjs'

export function formatDateTime(value, fallback = '') {
  if (!value) return fallback
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed.format('YYYY-MM-DD HH:mm:ss') : fallback
}

export function formatDate(value, fallback = '') {
  if (!value) return fallback
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed.format('YYYY-MM-DD') : fallback
}

// 文件大小：< 1024 KB 显示 x.x KB，否则显示 x.xx MB
export function formatFileSize(bytes) {
  const size = Number(bytes)
  if (!Number.isFinite(size) || size <= 0) return '0.0 KB'
  const kb = size / 1024
  if (kb < 1024) return `${kb.toFixed(1)} KB`
  return `${(kb / 1024).toFixed(2)} MB`
}

export function extractErrorMessage(error, fallback = '操作失败') {
  if (error && typeof error.message === 'string' && error.message) {
    return error.message
  }
  return fallback
}
