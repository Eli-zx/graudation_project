import * as echarts from 'echarts'
import { onBeforeUnmount, onMounted, watch } from 'vue'

export function useEChart(elRef, optionRef) {
  let chart = null
  let resizeObserver = null
  let resizeHandler = null

  function render() {
    if (!elRef.value) return
    if (!chart) {
      chart = echarts.init(elRef.value)
    }
    chart.setOption(optionRef.value || {}, { notMerge: true })
  }

  function resize() {
    if (chart) chart.resize()
  }

  onMounted(() => {
    render()
    if (typeof ResizeObserver !== 'undefined' && elRef.value) {
      resizeObserver = new ResizeObserver(() => resize())
      resizeObserver.observe(elRef.value)
    } else if (typeof window !== 'undefined') {
      resizeHandler = () => resize()
      window.addEventListener('resize', resizeHandler)
    }
  })

  watch(optionRef, () => render(), { deep: true })

  onBeforeUnmount(() => {
    if (resizeObserver) {
      resizeObserver.disconnect()
      resizeObserver = null
    }
    if (resizeHandler && typeof window !== 'undefined') {
      window.removeEventListener('resize', resizeHandler)
      resizeHandler = null
    }
    if (chart) {
      chart.dispose()
      chart = null
    }
  })

  return {
    getInstance: () => chart,
    resize,
  }
}
