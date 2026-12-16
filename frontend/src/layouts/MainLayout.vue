<template>
  <el-container class="main-layout">
    <el-aside
      class="main-aside"
      :width="isCollapse ? '64px' : '220px'"
    >
      <div class="brand">
        <span v-if="!isCollapse">保险合同电子归档</span>
        <span v-else>归档</span>
      </div>
      <el-menu
        :default-active="activeMenu"
        :collapse="isCollapse"
        :collapse-transition="false"
        router
        class="side-menu"
      >
        <el-menu-item
          v-for="menu in topMenus"
          :key="menu.key"
          :index="menu.path"
        >
          <el-icon>
            <component :is="iconFor(menu.key)" />
          </el-icon>
          <template #title>
            {{ menu.title }}
          </template>
        </el-menu-item>
        <el-sub-menu
          v-if="systemMenus.length > 0"
          index="system"
        >
          <template #title>
            <el-icon>
              <Setting />
            </el-icon>
            <span>系统管理</span>
          </template>
          <el-menu-item
            v-for="menu in systemMenus"
            :key="menu.key"
            :index="menu.path"
          >
            <el-icon>
              <component :is="iconFor(menu.key)" />
            </el-icon>
            <template #title>
              {{ menu.title }}
            </template>
          </el-menu-item>
        </el-sub-menu>
      </el-menu>
    </el-aside>

    <el-container class="main-container">
      <el-header class="main-header">
        <div class="header-left">
          <el-button
            text
            class="collapse-btn"
            :aria-label="isCollapse ? '展开菜单' : '收起菜单'"
            @click="isCollapse = !isCollapse"
          >
            <el-icon :size="18">
              <Expand v-if="isCollapse" />
              <Fold v-else />
            </el-icon>
          </el-button>
          <span class="page-title">{{ pageTitle }}</span>
        </div>
        <el-dropdown
          trigger="click"
          @command="handleCommand"
        >
          <span class="user-trigger">
            {{ displayName }}
            <el-icon class="user-arrow">
              <ArrowDown />
            </el-icon>
          </span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="change-password">
                修改密码
              </el-dropdown-item>
              <el-dropdown-item
                divided
                command="logout"
              >
                退出登录
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </el-header>

      <el-main class="main-content">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowDown,
  Collection,
  DataAnalysis,
  Document,
  Expand,
  Files,
  Fold,
  Key,
  Menu as MenuIcon,
  Setting,
  UploadFilled,
  User,
} from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'

const SYSTEM_MENU_KEYS = ['users', 'roles', 'products', 'audit']
const MENU_ICONS = {
  archives: Files,
  registration: UploadFilled,
  stats: DataAnalysis,
  users: User,
  roles: Key,
  products: Collection,
  audit: Document,
}

const route = useRoute()
const router = useRouter()
const store = useAuthStore()
const isCollapse = ref(false)

const topMenus = computed(() =>
  store.menus.filter((menu) => !SYSTEM_MENU_KEYS.includes(menu.key)),
)
const systemMenus = computed(() =>
  store.menus.filter((menu) => SYSTEM_MENU_KEYS.includes(menu.key)),
)
const pageTitle = computed(() => route.meta.title || '')
const displayName = computed(
  () => store.user?.real_name || store.user?.username || '用户',
)
const activeMenu = computed(() => {
  if (route.path.startsWith('/archives')) return '/archives'
  return route.path
})

function iconFor(key) {
  return MENU_ICONS[key] || MenuIcon
}

async function handleCommand(command) {
  if (command === 'change-password') {
    await router.push('/change-password')
    return
  }
  if (command === 'logout') {
    store.logout()
    await router.replace('/login')
  }
}
</script>

<style scoped>
.main-layout {
  height: 100vh;
}
.main-aside {
  background: #ffffff;
  border-right: 1px solid #ebeef5;
  transition: width 0.2s;
  overflow-x: hidden;
}
.brand {
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 15px;
  font-weight: 600;
  color: #409eff;
  border-bottom: 1px solid #ebeef5;
  white-space: nowrap;
}
.side-menu {
  border-right: none;
}
.main-container {
  min-width: 0;
}
.main-header {
  height: 56px;
  background: #ffffff;
  border-bottom: 1px solid #ebeef5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px 0 8px;
}
.header-left {
  display: flex;
  align-items: center;
  gap: 8px;
}
.collapse-btn {
  padding: 8px;
}
.page-title {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}
.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  color: #303133;
  font-size: 14px;
}
.user-arrow {
  font-size: 12px;
}
.main-content {
  padding: 20px;
  background: #f5f7fa;
  overflow: auto;
}
</style>
