<template>
  <el-tag
    :type="meta.tagType"
    size="small"
    effect="light"
  >
    {{ meta.label }}
  </el-tag>
</template>

<script setup>
import { computed } from 'vue'
import { ARCHIVE_STATUS } from '@/utils/constants'

const props = defineProps({
  status: {
    type: String,
    required: true,
  },
})

const meta = computed(
  () => ARCHIVE_STATUS[props.status] || { label: props.status, tagType: 'info' },
)
</script>
