import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('@/api/auth', () => ({
  register: vi.fn(),
  login: vi.fn(),
  getMe: vi.fn(),
  changePassword: vi.fn(),
}))

import * as authApi from '@/api/auth'
import { ApiError } from '@/api/request'
import { useAuthStore } from '@/stores/auth'
import { TOKEN_KEY } from '@/utils/constants'

const PROFILE = {
  id: 1,
  username: 'alice',
  real_name: '爱丽丝',
  phone: '13800000000',
  must_change_password: false,
  roles: [{ id: 1, code: 'business', name: '业务人员' }],
  permissions: ['archive:view', 'archive:create'],
  menus: [
    {
      key: 'archives',
      title: '合同档案',
      path: '/archives',
      permission: 'archive:view',
    },
  ],
}

describe('auth store', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('从 localStorage 初始化 token', () => {
    localStorage.setItem(TOKEN_KEY, 'stored-token')
    const store = useAuthStore()

    expect(store.token).toBe('stored-token')
    expect(store.isLoggedIn).toBe(true)
    expect(store.loaded).toBe(false)
  })

  it('login 成功后保存 token 与用户资料', async () => {
    authApi.login.mockResolvedValue({
      access_token: 'tok-1',
      must_change_password: false,
      user: PROFILE,
    })
    const store = useAuthStore()

    await store.login({ username: 'alice', password: 'Abcd1234' })

    expect(authApi.login).toHaveBeenCalledWith({
      username: 'alice',
      password: 'Abcd1234',
    })
    expect(store.token).toBe('tok-1')
    expect(localStorage.getItem(TOKEN_KEY)).toBe('tok-1')
    expect(store.user.username).toBe('alice')
    expect(store.user.must_change_password).toBe(false)
    expect(store.roles).toEqual(PROFILE.roles)
    expect(store.permissions).toEqual(PROFILE.permissions)
    expect(store.menus).toEqual(PROFILE.menus)
    expect(store.loaded).toBe(true)
    expect(store.hasPermission('archive:view')).toBe(true)
    expect(store.hasPermission('stats:view')).toBe(false)
    expect(store.isAdmin).toBe(false)
  })

  it('login 返回 must_change_password=true 时写入用户对象', async () => {
    authApi.login.mockResolvedValue({
      access_token: 'tok-2',
      must_change_password: true,
      user: { ...PROFILE, must_change_password: false },
    })
    const store = useAuthStore()

    await store.login({ username: 'alice', password: 'InitPass1' })

    expect(store.user.must_change_password).toBe(true)
  })

  it('login 失败时保持未登录状态并抛出错误', async () => {
    authApi.login.mockRejectedValue(
      new ApiError({ message: '用户名或密码错误', code: 'AUTH_INVALID_CREDENTIALS', status: 401 }),
    )
    const store = useAuthStore()

    await expect(store.login({ username: 'alice', password: 'Wrong' })).rejects.toMatchObject({
      code: 'AUTH_INVALID_CREDENTIALS',
    })
    expect(store.token).toBe('')
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
    expect(store.loaded).toBe(false)
    expect(store.isLoggedIn).toBe(false)
  })

  it('admin 角色绕过权限点检查', () => {
    const store = useAuthStore()
    store.roles = [{ id: 4, code: 'admin', name: '管理员' }]
    store.permissions = []

    expect(store.isAdmin).toBe(true)
    expect(store.hasPermission('anything:at-all')).toBe(true)
  })

  it('fetchMe 刷新资料并标记 loaded', async () => {
    localStorage.setItem(TOKEN_KEY, 'tok-existing')
    authApi.getMe.mockResolvedValue(PROFILE)
    const store = useAuthStore()

    const profile = await store.fetchMe()

    expect(profile).toEqual(PROFILE)
    expect(authApi.getMe).toHaveBeenCalledTimes(1)
    expect(store.user).toEqual(PROFILE)
    expect(store.roles).toEqual(PROFILE.roles)
    expect(store.permissions).toEqual(PROFILE.permissions)
    expect(store.menus).toEqual(PROFILE.menus)
    expect(store.loaded).toBe(true)
    expect(store.token).toBe('tok-existing')
  })

  it('fetchMe 失败时向上抛出（由守卫清除登录态）', async () => {
    authApi.getMe.mockRejectedValue(
      new ApiError({ message: '登录凭证无效', code: 'AUTH_TOKEN_INVALID', status: 401 }),
    )
    const store = useAuthStore()

    await expect(store.fetchMe()).rejects.toMatchObject({ status: 401 })
    expect(store.loaded).toBe(false)
  })

  it('changePassword 成功后刷新当前用户资料', async () => {
    authApi.changePassword.mockResolvedValue({ password_changed: true })
    authApi.getMe.mockResolvedValue({ ...PROFILE, must_change_password: false })
    const store = useAuthStore()
    store.applyProfile({ ...PROFILE, must_change_password: true })

    await store.changePassword({
      old_password: 'InitPass1',
      new_password: 'NewPass123',
    })

    expect(authApi.changePassword).toHaveBeenCalledWith({
      old_password: 'InitPass1',
      new_password: 'NewPass123',
    })
    expect(authApi.getMe).toHaveBeenCalledTimes(1)
    expect(store.user.must_change_password).toBe(false)
  })

  it('changePassword 失败时不调用 fetchMe', async () => {
    authApi.changePassword.mockRejectedValue(
      new ApiError({
        message: '原密码不正确',
        code: 'VALIDATION_ERROR',
        status: 400,
        errors: [{ field: 'old_password', message: '原密码不正确' }],
      }),
    )
    const store = useAuthStore()
    store.applyProfile(PROFILE)

    await expect(
      store.changePassword({ old_password: 'bad', new_password: 'NewPass123' }),
    ).rejects.toMatchObject({ code: 'VALIDATION_ERROR' })
    expect(authApi.getMe).not.toHaveBeenCalled()
  })

  it('logout 清空状态与本地 token', () => {
    const store = useAuthStore()
    store.token = 'tok'
    localStorage.setItem(TOKEN_KEY, 'tok')
    store.applyProfile(PROFILE)

    store.logout()

    expect(store.token).toBe('')
    expect(store.user).toBeNull()
    expect(store.roles).toEqual([])
    expect(store.permissions).toEqual([])
    expect(store.menus).toEqual([])
    expect(store.loaded).toBe(false)
    expect(store.isLoggedIn).toBe(false)
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })
})
