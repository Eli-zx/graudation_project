import { defineStore } from 'pinia'
import * as authApi from '@/api/auth'
import { TOKEN_KEY } from '@/utils/constants'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: localStorage.getItem(TOKEN_KEY) || '',
    user: null,
    roles: [],
    permissions: [],
    menus: [],
    loaded: false,
  }),
  getters: {
    isLoggedIn: (state) => Boolean(state.token),
    isAdmin: (state) => state.roles.some((role) => role.code === 'admin'),
    hasPermission(state) {
      return (code) => {
        if (state.roles.some((role) => role.code === 'admin')) return true
        return state.permissions.includes(code)
      }
    },
  },
  actions: {
    applyProfile(profile) {
      this.user = profile
      this.roles = profile?.roles || []
      this.permissions = profile?.permissions || []
      this.menus = profile?.menus || []
      this.loaded = true
    },
    async login(credentials) {
      const data = await authApi.login(credentials)
      this.token = data.access_token
      localStorage.setItem(TOKEN_KEY, data.access_token)
      this.applyProfile({
        ...data.user,
        must_change_password:
          data.must_change_password ?? data.user?.must_change_password ?? false,
      })
      return data
    },
    async fetchMe() {
      const profile = await authApi.getMe()
      this.applyProfile(profile)
      return profile
    },
    async changePassword(payload) {
      await authApi.changePassword(payload)
      await this.fetchMe()
    },
    logout() {
      this.token = ''
      this.user = null
      this.roles = []
      this.permissions = []
      this.menus = []
      this.loaded = false
      localStorage.removeItem(TOKEN_KEY)
    },
  },
})
