<template>
  <div class="result-page">
    <el-result
      icon="info"
      title="暂无可用功能"
      sub-title="当前账号未分配可用功能，请联系管理员"
    >
      <template #extra>
        <el-button @click="logout">
          退出登录
        </el-button>
      </template>
    </el-result>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const store = useAuthStore()

async function logout() {
  store.logout()
  await router.replace('/login')
}
</script>

<style scoped>
.result-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>
