import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory } from 'vue-router'

vi.mock('@/api/auth', () => ({
  register: vi.fn(),
  login: vi.fn(),
  getMe: vi.fn(),
  changePassword: vi.fn(),
}))

import * as authApi from '@/api/auth'
import { ApiError } from '@/api/request'
import { createAppRouter } from '@/router'
import { useAuthStore } from '@/stores/auth'
import { TOKEN_KEY } from '@/utils/constants'

function profile(overrides = {}) {
  return {
    id: 1,
    username: 'alice',
    real_name: '爱丽丝',
    phone: null,
    must_change_password: false,
    roles: [{ id: 1, code: 'business', name: '业务人员' }],
    permissions: ['archive:view'],
    menus: [{ key: 'archives', title: '合同档案', path: '/archives', permission: 'archive:view' }],
    ...overrides,
  }
}

function makeRouter() {
  return createAppRouter(createMemoryHistory())
}

describe('路由守卫', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('未登录访问受保护页面 → 跳转登录页并记录 redirect', async () => {
    const router = makeRouter()

    await router.push('/archives')

    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/archives')
  })

  it('已登录但资料未加载时先 fetchMe，再允许访问有权限页面', async () => {
    authApi.getMe.mockResolvedValue(profile())
    const store = useAuthStore()
    store.token = 'tok-1'
    localStorage.setItem(TOKEN_KEY, 'tok-1')
    const router = makeRouter()

    await router.push('/archives')

    expect(authApi.getMe).toHaveBeenCalledTimes(1)
    expect(store.loaded).toBe(true)
    expect(store.user.username).toBe('alice')
    expect(router.currentRoute.value.path).toBe('/archives')
  })

  it('fetchMe 失败（token 失效）→ 清除登录态并跳登录页', async () => {
    authApi.getMe.mockRejectedValue(
      new ApiError({ message: '登录凭证无效', code: 'AUTH_TOKEN_INVALID', status: 401 }),
    )
    const store = useAuthStore()
    store.token = 'bad-token'
    localStorage.setItem(TOKEN_KEY, 'bad-token')
    const router = makeRouter()

    await router.push('/archives?status=archived')

    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/archives?status=archived')
    expect(store.token).toBe('')
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })

  it('强制改密用户访问业务页面被拦截到 /change-password', async () => {
    const store = useAuthStore()
    store.token = 'tok'
    store.loaded = true
    store.applyProfile(profile({ must_change_password: true }))
    const router = makeRouter()

    await router.push('/archives')
    expect(router.currentRoute.value.path).toBe('/change-password')

    await router.push('/stats')
    expect(router.currentRoute.value.path).toBe('/change-password')

    await router.push('/change-password')
    expect(router.currentRoute.value.path).toBe('/change-password')
  })

  it('强制改密用户访问登录页也会被引导到改密页', async () => {
    const store = useAuthStore()
    store.token = 'tok'
    store.loaded = true
    store.applyProfile(profile({ must_change_password: true }))
    const router = makeRouter()

    await router.push('/login')

    expect(router.currentRoute.value.path).toBe('/change-password')
  })

  it('无权限点访问页面 → 403', async () => {
    const store = useAuthStore()
    store.token = 'tok'
    store.loaded = true
    store.applyProfile(profile({ permissions: ['archive:view'] }))
    const router = makeRouter()

    await router.push('/system/users')
    expect(router.currentRoute.value.path).toBe('/403')

    await router.push('/archives')
    expect(router.currentRoute.value.path).toBe('/archives')
  })

  it('admin 角色绕过权限点检查', async () => {
    const store = useAuthStore()
    store.token = 'tok'
    store.loaded = true
    store.applyProfile(
      profile({
        roles: [{ id: 4, code: 'admin', name: '管理员' }],
        permissions: [],
        menus: [{ key: 'users', title: '用户管理', path: '/system/users', permission: 'user:manage' }],
      }),
    )
    const router = makeRouter()

    await router.push('/system/users')

    expect(router.currentRoute.value.path).toBe('/system/users')
  })

  it('已登录访问登录页或注册页 → 重定向第一个可用菜单', async () => {
    const store = useAuthStore()
    store.token = 'tok'
    store.loaded = true
    store.applyProfile(profile())
    const router = makeRouter()

    await router.push('/login')
    expect(router.currentRoute.value.path).toBe('/archives')

    await router.push('/register')
    expect(router.currentRoute.value.path).toBe('/archives')
  })

  it('根路径重定向到第一个可用菜单；无菜单 → /no-permission', async () => {
    const store = useAuthStore()
    store.token = 'tok'
    store.loaded = true
    store.applyProfile(
      profile({
        permissions: ['archive:view', 'archive:create'],
        menus: [
          { key: 'registration', title: '业务登记', path: '/registration', permission: 'archive:create' },
          { key: 'archives', title: '合同档案', path: '/archives', permission: 'archive:view' },
        ],
      }),
    )
    const router = makeRouter()
    await router.push('/')
    expect(router.currentRoute.value.path).toBe('/registration')

    store.applyProfile(profile({ permissions: [], menus: [] }))
    await router.push('/')
    expect(router.currentRoute.value.path).toBe('/no-permission')
  })

  it('未知路径重定向到 /404，afterEach 设置页面标题', async () => {
    const store = useAuthStore()
    store.token = 'tok'
    store.loaded = true
    store.applyProfile(profile())
    const router = makeRouter()

    await router.push('/archives')
    expect(document.title).toBe('合同档案 - 保险合同电子归档系统')

    await router.push('/not-exist/path')
    expect(router.currentRoute.value.path).toBe('/404')
    expect(document.title).toBe('页面不存在 - 保险合同电子归档系统')
  })
})
