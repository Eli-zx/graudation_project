<template>
  <div
    ref="chartRef"
    v-loading="loading"
    class="echart-container"
    :style="{ height }"
  />
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useEChart } from '@/composables/useEChart'

const props = defineProps({
  option: { type: Object, default: () => ({}) },
  loading: { type: Boolean, default: false },
  height: { type: String, default: '300px' },
})

const emit = defineEmits(['chart-click'])

const chartRef = ref(null)
const optionRef = computed(() => props.option)

const { getInstance } = useEChart(chartRef, optionRef)

onMounted(() => {
  const chart = getInstance()
  if (chart) {
    chart.on('click', (params) => emit('chart-click', params))
  }
})
</script>

<style scoped>
.echart-container {
  width: 100%;
}
</style>
