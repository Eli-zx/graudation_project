<template>
  <el-tag
    type="info"
    size="small"
    effect="plain"
  >
    {{ label }}
  </el-tag>
</template>

<script setup>
import { computed } from 'vue'
import { FILE_CATEGORY } from '@/utils/constants'

const props = defineProps({
  category: {
    type: String,
    required: true,
  },
})

const label = computed(() => FILE_CATEGORY[props.category]?.label || props.category)
</script>
