<template>
  <div class="placeholder-view">
    <el-card shadow="never">
      <el-empty :description="`${title} 页面建设中`" />
    </el-card>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const title = computed(() => route.meta.title || '功能')
</script>

<style scoped>
.placeholder-view {
  padding: 24px;
}
</style>
