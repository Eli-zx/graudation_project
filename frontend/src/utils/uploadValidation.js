export const ALLOWED_EXTENSIONS = ['pdf', 'ofd', 'jpg', 'jpeg', 'png']
export const MAX_UPLOAD_FILES = 10
export const MAX_UPLOAD_SIZE_BYTES = 20 * 1024 * 1024

export function getFileExtension(filename) {
  if (typeof filename !== 'string') return ''
  const base = filename.replace(/\\/g, '/').split('/').pop() || ''
  const index = base.lastIndexOf('.')
  if (index <= 0 || index === base.length - 1) return ''
  return base.slice(index + 1).toLowerCase()
}

export function defaultContractName(filename) {
  if (typeof filename !== 'string') return ''
  const base = filename.replace(/\\/g, '/').split('/').pop() || ''
  const index = base.lastIndexOf('.')
  if (index <= 0) return base.trim()
  return base.slice(0, index).trim() || base.trim()
}

export function isAllowedExtension(filename) {
  return ALLOWED_EXTENSIONS.includes(getFileExtension(filename))
}

export function validateFile(file, { maxBytes = MAX_UPLOAD_SIZE_BYTES } = {}) {
  if (!file || typeof file.name !== 'string') {
    return '文件无效'
  }
  if (!isAllowedExtension(file.name)) {
    return '不支持的文件格式：仅支持 PDF、OFD、JPG、PNG'
  }
  if (typeof file.size === 'number') {
    if (file.size <= 0) return '文件内容为空'
    if (file.size > maxBytes) {
      const maxMb = Math.round(maxBytes / (1024 * 1024))
      return `文件大小超过 ${maxMb} MB 限制`
    }
  }
  return ''
}

export function validateFiles(
  files,
  { existingCount = 0, maxCount = MAX_UPLOAD_FILES, maxBytes = MAX_UPLOAD_SIZE_BYTES } = {},
) {
  const validFiles = []
  const errors = []
  let countErrorAdded = false
  for (const file of files || []) {
    const error = validateFile(file, { maxBytes })
    if (error) {
      errors.push(`${file?.name || '文件'}：${error}`)
      continue
    }
    if (existingCount + validFiles.length >= maxCount) {
      if (!countErrorAdded) {
        errors.push(`单次最多上传 ${maxCount} 个文件`)
        countErrorAdded = true
      }
      continue
    }
    validFiles.push(file)
  }
  return { validFiles, errors }
}

export function buildUploadMetadata(rows) {
  return (rows || []).map((row) => {
    const remark = (row.remark || '').trim()
    return {
      contract_name: (row.contract_name || '').trim(),
      category: row.category,
      remark: remark || null,
    }
  })
}
