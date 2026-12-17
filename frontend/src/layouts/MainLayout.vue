<template>
  <el-container class="main-layout">
    <el-aside
      class="main-aside"
      :width="isCollapse ? '68px' : '236px'"
    >
      <div
        class="brand"
        :class="{ 'is-collapsed': isCollapse }"
      >
        <div class="brand-seal">
          档
        </div>
        <div
          v-if="!isCollapse"
          class="brand-text"
        >
          <span class="brand-name">保险合同电子归档</span>
          <span class="brand-sub">INSURANCE ARCHIVE</span>
        </div>
      </div>

      <div
        v-if="!isCollapse"
        class="menu-caption"
      >
        工作台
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

      <div
        v-if="!isCollapse"
        class="aside-foot"
      >
        <span class="foot-line" />
        <span>ARCHIVE · 2027</span>
      </div>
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
          <div class="header-titles">
            <span class="header-eyebrow">INSURANCE CONTRACT ARCHIVE</span>
            <span class="page-title">{{ pageTitle }}</span>
          </div>
        </div>

        <div class="header-right">
          <span class="header-date">{{ todayLabel }}</span>
          <span class="header-divider" />
          <el-dropdown
            trigger="click"
            @command="handleCommand"
          >
            <span class="user-trigger">
              <span class="user-avatar">{{ userInitial }}</span>
              <span class="user-meta">
                <span class="user-name">{{ displayName }}</span>
                <span class="user-account">{{ store.user?.username || '' }}</span>
              </span>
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
        </div>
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
import dayjs from 'dayjs'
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
  Tickets,
  UploadFilled,
  User,
} from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'

const SYSTEM_MENU_KEYS = ['users', 'roles', 'products', 'audit']
const MENU_ICONS = {
  archives: Files,
  policies: Tickets,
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
const userInitial = computed(() => displayName.value.slice(0, 1))
const todayLabel = computed(() => dayjs().format('YYYY.MM.DD'))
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
  background: var(--ink-deep);
  border-right: 1px solid rgba(216, 189, 145, 0.16);
  transition: width 0.2s ease;
  overflow-x: hidden;
  display: flex;
  flex-direction: column;
  position: relative;
}
.main-aside::after {
  content: '';
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: 1px;
  background: rgba(216, 189, 145, 0.22);
}
.brand {
  height: 76px;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 20px;
  border-bottom: 1px solid rgba(216, 189, 145, 0.16);
  white-space: nowrap;
}
.brand.is-collapsed {
  padding: 0;
  justify-content: center;
}
.brand-seal {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--brass-soft);
  color: var(--brass-soft);
  font-family: var(--serif);
  font-size: 18px;
  font-weight: 700;
  line-height: 1;
  border-radius: 3px;
}
.brand-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.brand-name {
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: #f6f1e7;
}
.brand-sub {
  font-size: 9px;
  letter-spacing: 0.2em;
  color: rgba(216, 189, 145, 0.78);
}
.menu-caption {
  padding: 18px 22px 8px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.22em;
  color: rgba(246, 241, 231, 0.38);
}
.side-menu {
  flex: 1;
  border-right: none;
  background: transparent;
  --el-menu-bg-color: transparent;
  --el-menu-text-color: rgba(246, 241, 231, 0.72);
  --el-menu-active-color: #fffdf8;
  --el-menu-hover-bg-color: rgba(255, 253, 248, 0.06);
  --el-menu-item-height: 44px;
  padding: 0 10px;
}
.side-menu :deep(.el-menu-item),
.side-menu :deep(.el-sub-menu__title) {
  border-radius: 4px;
  margin: 2px 0;
  font-size: 13.5px;
  letter-spacing: 0.03em;
  color: rgba(246, 241, 231, 0.72);
}
.side-menu :deep(.el-menu-item:hover),
.side-menu :deep(.el-sub-menu__title:hover) {
  background: rgba(255, 253, 248, 0.06);
  color: #fffdf8;
}
.side-menu :deep(.el-menu-item.is-active) {
  background: rgba(173, 127, 67, 0.18);
  color: #fffdf8;
  font-weight: 600;
  position: relative;
}
.side-menu :deep(.el-menu-item.is-active::before) {
  content: '';
  position: absolute;
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 2px;
  background: var(--brass-soft);
}
.side-menu :deep(.el-sub-menu .el-menu) {
  background: transparent;
}
.side-menu :deep(.el-sub-menu .el-menu-item) {
  padding-left: 44px !important;
  min-width: auto;
}
.side-menu :deep(.el-icon) {
  color: rgba(216, 189, 145, 0.85);
}
.aside-foot {
  padding: 18px 22px 20px;
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 9.5px;
  letter-spacing: 0.2em;
  color: rgba(246, 241, 231, 0.32);
}
.foot-line {
  width: 20px;
  height: 1px;
  background: rgba(216, 189, 145, 0.45);
}
.main-container {
  min-width: 0;
  background: var(--paper);
}
.main-header {
  height: 72px;
  background: var(--surface);
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 28px 0 16px;
}
.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}
.collapse-btn {
  padding: 8px;
  color: var(--text-2);
}
.header-titles {
  display: flex;
  flex-direction: column;
  gap: 3px;
  line-height: 1.1;
}
.header-eyebrow {
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.22em;
  color: var(--brass);
}
.page-title {
  font-family: var(--serif);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--ink);
}
.header-right {
  display: flex;
  align-items: center;
  gap: 16px;
}
.header-date {
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.08em;
  color: var(--muted);
}
.header-divider {
  width: 1px;
  height: 22px;
  background: var(--line);
}
.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  color: var(--text);
}
.user-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--ink);
  color: #f6f1e7;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--serif);
  font-size: 14px;
  font-weight: 700;
}
.user-meta {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  text-align: left;
}
.user-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.user-account {
  font-size: 10.5px;
  color: var(--muted);
  letter-spacing: 0.03em;
}
.user-arrow {
  font-size: 12px;
  color: var(--muted);
}
.main-content {
  padding: 24px 28px 32px;
  background: var(--paper);
  overflow: auto;
}
</style>
