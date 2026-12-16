import { describe, expect, it } from 'vitest'
import {
  buildMonthlyArchivedDrilldown,
  buildMonthlyRegisteredDrilldown,
  buildProductDrilldown,
  buildRegistrarDrilldown,
  buildStatusDrilldown,
  monthRangeToIso,
} from '@/utils/drilldown'

describe('drilldown 下钻参数映射纯函数', () => {
  it('状态下钻映射为归档列表 status 查询', () => {
    expect(buildStatusDrilldown('pending_archive')).toEqual({
      path: '/archives',
      query: { status: 'pending_archive' },
    })
  })

  it('险种与登记人下钻映射为对应 ID 查询参数', () => {
    expect(buildProductDrilldown(3)).toEqual({
      path: '/archives',
      query: { product_id: '3' },
    })
    expect(buildRegistrarDrilldown(7)).toEqual({
      path: '/archives',
      query: { registered_by: '7' },
    })
  })

  it('monthRangeToIso 计算 UTC 月份首尾边界（含平年/闰年二月与跨年）', () => {
    expect(monthRangeToIso('2026-02')).toEqual({
      from: '2026-02-01T00:00:00.000Z',
      to: '2026-02-28T23:59:59.999Z',
    })
    expect(monthRangeToIso('2024-02')).toEqual({
      from: '2024-02-01T00:00:00.000Z',
      to: '2024-02-29T23:59:59.999Z',
    })
    expect(monthRangeToIso('2026-12')).toEqual({
      from: '2026-12-01T00:00:00.000Z',
      to: '2026-12-31T23:59:59.999Z',
    })
    expect(monthRangeToIso('2026-01')).toEqual({
      from: '2026-01-01T00:00:00.000Z',
      to: '2026-01-31T23:59:59.999Z',
    })
  })

  it('monthRangeToIso 拒绝非法月份格式', () => {
    expect(() => monthRangeToIso('2026-13')).toThrow()
    expect(() => monthRangeToIso('2026-00')).toThrow()
    expect(() => monthRangeToIso('2026/02')).toThrow()
    expect(() => monthRangeToIso('')).toThrow()
    expect(() => monthRangeToIso(null)).toThrow()
  })

  it('月度登记趋势下钻使用登记时间范围', () => {
    expect(buildMonthlyRegisteredDrilldown('2026-02')).toEqual({
      path: '/archives',
      query: {
        registered_from: '2026-02-01T00:00:00.000Z',
        registered_to: '2026-02-28T23:59:59.999Z',
      },
    })
  })

  it('月度归档趋势下钻限定已归档并使用归档时间范围', () => {
    expect(buildMonthlyArchivedDrilldown('2026-03')).toEqual({
      path: '/archives',
      query: {
        status: 'archived',
        archived_from: '2026-03-01T00:00:00.000Z',
        archived_to: '2026-03-31T23:59:59.999Z',
      },
    })
  })
})
