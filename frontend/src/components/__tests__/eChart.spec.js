import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'

const { initMock, chartMock } = vi.hoisted(() => {
  const chart = {
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    on: vi.fn(),
  }
  return { initMock: vi.fn(() => chart), chartMock: chart }
})

vi.mock('echarts', () => ({ init: initMock }))

import EChart from '@/components/EChart.vue'

describe('EChart / useEChart', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('挂载时初始化图表并 setOption，option 变化时更新，卸载时 dispose', async () => {
    const wrapper = mount(EChart, {
      props: { option: { series: [{ type: 'bar', data: [1, 2] }] }, height: '320px' },
      global: { directives: { loading: {} } },
    })

    expect(initMock).toHaveBeenCalledTimes(1)
    expect(chartMock.setOption).toHaveBeenCalledTimes(1)
    expect(chartMock.on).toHaveBeenCalledWith('click', expect.any(Function))
    expect(wrapper.find('.echart-container').attributes('style')).toContain('height: 320px')

    await wrapper.setProps({ option: { series: [{ type: 'bar', data: [3] }] } })
    await nextTick()
    expect(chartMock.setOption).toHaveBeenCalledTimes(2)
    expect(chartMock.setOption.mock.calls[1][0]).toEqual({
      series: [{ type: 'bar', data: [3] }],
    })

    wrapper.unmount()
    expect(chartMock.dispose).toHaveBeenCalledTimes(1)
  })

  it('图表点击事件向父组件 emit chart-click', async () => {
    const wrapper = mount(EChart, {
      props: { option: {} },
      global: { directives: { loading: {} } },
    })

    const clickHandler = chartMock.on.mock.calls.find((call) => call[0] === 'click')[1]
    clickHandler({ name: '归档' })

    expect(wrapper.emitted('chart-click')).toEqual([[{ name: '归档' }]])
  })
})
