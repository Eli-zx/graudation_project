import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import MainLayout from '@/layouts/MainLayout.vue'
import Login from '@/views/Login.vue'
import Register from '@/views/Register.vue'
import ChangePassword from '@/views/ChangePassword.vue'
import Forbidden from '@/views/Forbidden.vue'
import NotFound from '@/views/NotFound.vue'
import NoPermission from '@/views/NoPermission.vue'

const ArchiveList = () => import('@/views/ArchiveList.vue')
const PolicyList = () => import('@/views/PolicyList.vue')
const ArchiveDetail = () => import('@/views/ArchiveDetail.vue')
const Registration = () => import('@/views/Registration.vue')
const StatsDashboard = () => import('@/views/StatsDashboard.vue')
const UserManagement = () => import('@/views/system/UserManagement.vue')
const RolePermission = () => import('@/views/system/RolePermission.vue')
const ProductManagement = () => import('@/views/system/ProductManagement.vue')
const AuditLog = () => import('@/views/system/AuditLog.vue')

export const routes = [
  {
    path: '/login',
    name: 'Login',
    component: Login,
    meta: { public: true, title: '登录' },
  },
  {
    path: '/register',
    name: 'Register',
    component: Register,
    meta: { public: true, title: '注册' },
  },
  {
    path: '/',
    component: MainLayout,
    meta: { requiresAuth: true },
    children: [
      {
        path: 'archives',
        name: 'Archives',
        component: ArchiveList,
        meta: { title: '合同档案', permission: 'archive:view' },
      },
      {
        path: 'archives/:id',
        name: 'ArchiveDetail',
        component: ArchiveDetail,
        meta: { title: '档案详情', permission: 'archive:view' },
      },
      {
        path: 'policies',
        name: 'PolicyLedger',
        component: PolicyList,
        meta: { title: '保单台账', permission: 'archive:view' },
      },
      {
        path: 'registration',
        name: 'Registration',
        component: Registration,
        meta: { title: '业务登记', permission: 'archive:create' },
      },
      {
        path: 'stats',
        name: 'Stats',
        component: StatsDashboard,
        meta: { title: '统计看板', permission: 'stats:view' },
      },
      {
        path: 'system/users',
        name: 'UserManagement',
        component: UserManagement,
        meta: { title: '用户管理', permission: 'user:manage' },
      },
      {
        path: 'system/roles',
        name: 'RolePermission',
        component: RolePermission,
        meta: { title: '角色权限设置', permission: 'role:manage' },
      },
      {
        path: 'system/products',
        name: 'ProductManagement',
        component: ProductManagement,
        meta: { title: '险种字典管理', permission: 'product:manage' },
      },
      {
        path: 'system/audit',
        name: 'AuditLog',
        component: AuditLog,
        meta: { title: '审计日志', permission: 'audit:view' },
      },
      {
        path: 'no-permission',
        name: 'NoPermission',
        component: NoPermission,
        meta: { title: '无可用功能' },
      },
    ],
  },
  {
    path: '/change-password',
    name: 'ChangePassword',
    component: ChangePassword,
    meta: { requiresAuth: true, title: '修改密码' },
  },
  {
    path: '/403',
    name: 'Forbidden',
    component: Forbidden,
    meta: { requiresAuth: true, title: '无权访问' },
  },
  {
    path: '/404',
    name: 'NotFound',
    component: NotFound,
    meta: { requiresAuth: true, title: '页面不存在' },
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/404',
  },
]

export function setupRouterGuard(router) {
  router.beforeEach(async (to) => {
    const store = useAuthStore()

    // 1. 公开页：已登录访问登录/注册页 → 重定向首页
    if (to.meta.public) {
      if (store.isLoggedIn && ['/login', '/register'].includes(to.path)) {
        return { path: '/' }
      }
      return true
    }

    // 2. 需要登录但无 token → 记录原路径跳登录
    if (!store.token) {
      return { path: '/login', query: { redirect: to.fullPath } }
    }

    // 3. 有 token 但资料未加载 → 拉取当前用户；失败则清除登录态回登录页
    if (!store.loaded) {
      try {
        await store.fetchMe()
      } catch {
        store.logout()
        return { path: '/login', query: { redirect: to.fullPath } }
      }
    }

    // 4. 强制改密：仅允许停留在修改密码页
    if (store.user?.must_change_password && to.path !== '/change-password') {
      return { path: '/change-password' }
    }

    // 5. 根路径 → 第一个可用菜单；无菜单 → 无可用功能页
    if (to.path === '/') {
      const firstMenu = store.menus.length > 0 ? store.menus[0] : null
      if (firstMenu?.path) return { path: firstMenu.path }
      return { path: '/no-permission' }
    }

    // 6. 权限点校验
    if (to.meta.permission && !store.hasPermission(to.meta.permission)) {
      return { path: '/403' }
    }
    return true
  })

  router.afterEach((to) => {
    const title = to.meta.title
    document.title = title ? `${title} - 保险合同电子归档系统` : '保险合同电子归档系统'
  })
}

export function createAppRouter(history = createWebHistory()) {
  const router = createRouter({ history, routes })
  setupRouterGuard(router)
  return router
}

const router = createAppRouter()

export default router
