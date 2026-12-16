import axios from 'axios'
import { ElMessage } from 'element-plus'
import { TOKEN_KEY } from '@/utils/constants'

export class ApiError extends Error {
  constructor({ message, code = 'UNKNOWN_ERROR', status = 0, errors = null }) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.errors = errors
  }
}

let unauthorizedHandler = () => {
  if (typeof window !== 'undefined') {
    window.location.href = '/login'
  }
}
let passwordChangeRequiredHandler = () => {}

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = typeof handler === 'function' ? handler : () => {}
}

export function setPasswordChangeRequiredHandler(handler) {
  passwordChangeRequiredHandler = typeof handler === 'function' ? handler : () => {}
}

const http = axios.create({
  baseURL: '/api/v1',
  timeout: 15000,
})

http.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY)
  if (token) {
    config.headers = config.headers || {}
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

async function readBlobText(data) {
  if (typeof data.text === 'function') {
    return await data.text()
  }
  if (typeof FileReader !== 'undefined') {
    return await new Promise((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
      reader.onerror = () => reject(reader.error)
      reader.readAsText(data)
    })
  }
  return ''
}

async function parseBlobError(data) {
  try {
    const text = await readBlobText(data)
    const parsed = JSON.parse(text)
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

http.interceptors.response.use(
  (response) => {
    // 二进制响应（预览/下载/导出）返回完整 axios response，由调用方处理 Blob
    if (response.config?.responseType === 'blob') {
      return response
    }
    const body = response.data
    if (body && typeof body === 'object' && 'data' in body && 'code' in body) {
      return body.data
    }
    return body
  },
  async (error) => {
    const config = error?.config || {}
    const response = error?.response
    let payload = {}
    if (response) {
      let data = response.data
      if (data instanceof Blob) {
        data = await parseBlobError(data)
      }
      if (data && typeof data === 'object') {
        payload = data
      }
    }
    const status = response?.status ?? 0
    const code = payload.code || (status ? `HTTP_${status}` : 'NETWORK_ERROR')
    const message =
      payload.message || (status ? `请求失败（${status}）` : '网络异常，请检查网络连接')
    const apiError = new ApiError({
      message,
      code,
      status,
      errors: payload.errors || null,
    })

    if (status === 401 && !config.skipAuthRedirect) {
      unauthorizedHandler(apiError)
    } else if (status === 423) {
      passwordChangeRequiredHandler(apiError)
    }
    if (!config.silent) {
      ElMessage.error(message)
    }
    return Promise.reject(apiError)
  },
)

export default http
