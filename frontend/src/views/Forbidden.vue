<template>
  <div class="result-page">
    <el-result
      icon="warning"
      title="403"
      sub-title="无权访问该页面"
    >
      <template #extra>
        <el-button
          type="primary"
          @click="goHome"
        >
          返回首页
        </el-button>
      </template>
    </el-result>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'

const router = useRouter()

function goHome() {
  router.replace('/')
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
