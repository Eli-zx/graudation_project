import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('element-plus', () => ({
  ElMessage: { error: vi.fn(), success: vi.fn(), warning: vi.fn() },
}))

import { ElMessage } from 'element-plus'
import http, {
  ApiError,
  setPasswordChangeRequiredHandler,
  setUnauthorizedHandler,
} from '@/api/request'
import { TOKEN_KEY } from '@/utils/constants'

function successAdapter(data, status = 200) {
  return async (config) => ({
    data,
    status,
    statusText: 'OK',
    headers: {},
    config,
    request: {},
  })
}

function rejectAdapter(status, data) {
  return async (config) => {
    throw { config, response: { status, data } }
  }
}

describe('request 封装（401/423 与错误归一化 mock 测试）', () => {
  let unauthorizedHandler
  let passwordHandler

  beforeEach(() => {
    localStorage.clear()
    vi.clearAllMocks()
    unauthorizedHandler = vi.fn()
    passwordHandler = vi.fn()
    setUnauthorizedHandler(unauthorizedHandler)
    setPasswordChangeRequiredHandler(passwordHandler)
  })

  it('成功响应解包 data 字段', async () => {
    const result = await http.get('/demo', {
      adapter: successAdapter({ code: 'OK', message: 'ok', data: { id: 7 } }),
    })

    expect(result).toEqual({ id: 7 })
  })

  it('请求头自动附带 Bearer token', async () => {
    localStorage.setItem(TOKEN_KEY, 'token-abc')
    let captured
    await http.get('/demo', {
      adapter: async (config) => {
        captured = config
        return successAdapter({ code: 'OK', message: 'ok', data: null })(config)
      },
    })

    const header = captured.headers.Authorization ?? captured.headers.get?.('Authorization')
    expect(header).toBe('Bearer token-abc')
  })

  it('blob 响应返回完整 axios response', async () => {
    const blob = new Blob(['pdf-bytes'])
    const response = await http.get('/archives/1/download', {
      responseType: 'blob',
      adapter: successAdapter(blob),
    })

    expect(response.status).toBe(200)
    expect(response.data).toBe(blob)
  })

  it('401 触发未授权处理器并提示错误', async () => {
    const error = await http
      .get('/archives', {
        adapter: rejectAdapter(401, {
          code: 'AUTH_REQUIRED',
          message: '请先登录',
          request_id: 'req-1',
        }),
      })
      .catch((err) => err)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ code: 'AUTH_REQUIRED', status: 401, message: '请先登录' })
    expect(unauthorizedHandler).toHaveBeenCalledTimes(1)
    expect(ElMessage.error).toHaveBeenCalledWith('请先登录')
  })

  it('401 且 skipAuthRedirect=true 时不触发未授权处理器', async () => {
    const error = await http
      .post(
        '/auth/login',
        { username: 'a', password: 'b' },
        {
          skipAuthRedirect: true,
          adapter: rejectAdapter(401, {
            code: 'AUTH_INVALID_CREDENTIALS',
            message: '用户名或密码错误',
          }),
        },
      )
      .catch((err) => err)

    expect(error.code).toBe('AUTH_INVALID_CREDENTIALS')
    expect(unauthorizedHandler).not.toHaveBeenCalled()
  })

  it('423 触发强制改密处理器', async () => {
    const error = await http
      .get('/archives', {
        adapter: rejectAdapter(423, {
          code: 'PASSWORD_CHANGE_REQUIRED',
          message: '请先修改密码',
        }),
      })
      .catch((err) => err)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ code: 'PASSWORD_CHANGE_REQUIRED', status: 423 })
    expect(passwordHandler).toHaveBeenCalledTimes(1)
    expect(unauthorizedHandler).not.toHaveBeenCalled()
  })

  it('400 校验错误保留字段错误列表', async () => {
    const errors = [{ field: 'password', message: '密码长度不能少于 8 位' }]
    const error = await http
      .post('/auth/register', {}, { adapter: rejectAdapter(400, { code: 'VALIDATION_ERROR', message: '参数校验失败', errors }) })
      .catch((err) => err)

    expect(error.code).toBe('VALIDATION_ERROR')
    expect(error.status).toBe(400)
    expect(error.errors).toEqual(errors)
    expect(ElMessage.error).toHaveBeenCalledWith('参数校验失败')
  })

  it('silent=true 时不弹出全局错误提示', async () => {
    const error = await http
      .post('/auth/login', {}, { silent: true, adapter: rejectAdapter(401, { code: 'AUTH_INVALID_CREDENTIALS', message: '用户名或密码错误' }) })
      .catch((err) => err)

    expect(error.code).toBe('AUTH_INVALID_CREDENTIALS')
    expect(ElMessage.error).not.toHaveBeenCalled()
  })

  it('blob 请求失败时解析 Blob 中的 JSON 错误体', async () => {
    const blob = new Blob(
      [JSON.stringify({ code: 'OFD_PREVIEW_FAILED', message: 'OFD 预览转换失败，请下载原文件查看' })],
      { type: 'application/json' },
    )
    const error = await http
      .get('/archives/1/preview', {
        responseType: 'blob',
        adapter: rejectAdapter(422, blob),
      })
      .catch((err) => err)

    expect(error).toMatchObject({
      code: 'OFD_PREVIEW_FAILED',
      status: 422,
      message: 'OFD 预览转换失败，请下载原文件查看',
    })
  })

  it('网络异常归一化为 NETWORK_ERROR', async () => {
    const error = await http
      .get('/demo', {
        adapter: async () => {
          throw new Error('Network Error')
        },
      })
      .catch((err) => err)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      code: 'NETWORK_ERROR',
      status: 0,
      message: '网络异常，请检查网络连接',
    })
    expect(ElMessage.error).toHaveBeenCalledWith('网络异常，请检查网络连接')
  })
})
