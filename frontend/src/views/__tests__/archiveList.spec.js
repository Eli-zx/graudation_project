import { describe, expect, it } from 'vitest'
import {
  buildListParams,
  buildRouteQuery,
  createDefaultFilters,
  filtersToQuery,
  queryToFilters,
  queryToPagination,
} from '@/views/archiveListQuery'

describe('archiveListQuery 筛选 URL 同步纯函数', () => {
  it('默认筛选条件', () => {
    expect(createDefaultFilters()).toEqual({
      policy_number: '',
      policy_number_mode: 'exact',
      contract_name: '',
      product_id: null,
      policyholder_name: '',
      insured_name: '',
      id_number: '',
      status: [],
      registered_by: null,
      registeredRange: null,
      archivedRange: null,
    })
  })

  it('filtersToQuery 去除空值、trim 关键字并按规则序列化', () => {
    const filters = createDefaultFilters()
    filters.policy_number = '  P-0001  '
    filters.policy_number_mode = 'fuzzy'
    filters.contract_name = '  主合同 '
    filters.policyholder_name = '   '
    filters.product_id = 3
    filters.status = ['pending_archive', 'archived']
    filters.registered_by = 2
    filters.registeredRange = [
      new Date('2026-02-01T00:00:00Z'),
      new Date('2026-02-28T23:59:59Z'),
    ]

    expect(filtersToQuery(filters)).toEqual({
      policy_number: 'P-0001',
      policy_number_mode: 'fuzzy',
      contract_name: '主合同',
      product_id: '3',
      registered_by: '2',
      status: 'pending_archive,archived',
      registered_from: '2026-02-01T00:00:00.000Z',
      registered_to: '2026-02-28T23:59:59.000Z',
    })
  })

  it('filtersToQuery 精确模式不写 policy_number_mode，空条件返回空对象', () => {
    const filters = createDefaultFilters()
    expect(filtersToQuery(filters)).toEqual({})

    filters.policy_number = 'P-0001'
    expect(filtersToQuery(filters)).toEqual({ policy_number: 'P-0001' })
  })

  it('queryToFilters 解析合法 URL 参数', () => {
    const filters = queryToFilters({
      policy_number: ' P-0002 ',
      policy_number_mode: 'fuzzy',
      contract_name: ' 批单 ',
      product_id: '5',
      policyholder_name: '张三',
      insured_name: '李四',
      id_number: ' 360102199001011234 ',
      status: 'archived,pending_correction,unknown',
      registered_by: '7',
      registered_from: '2026-02-01T00:00:00.000Z',
      registered_to: '2026-02-28T23:59:59.000Z',
      archived_from: '2026-03-01',
      archived_to: '2026-03-31',
    })

    expect(filters.policy_number).toBe('P-0002')
    expect(filters.policy_number_mode).toBe('fuzzy')
    expect(filters.contract_name).toBe('批单')
    expect(filters.product_id).toBe(5)
    expect(filters.policyholder_name).toBe('张三')
    expect(filters.insured_name).toBe('李四')
    expect(filters.id_number).toBe('360102199001011234')
    expect(filters.status).toEqual(['archived', 'pending_correction'])
    expect(filters.registered_by).toBe(7)
    expect(filters.registeredRange.map((d) => d.toISOString())).toEqual([
      '2026-02-01T00:00:00.000Z',
      '2026-02-28T23:59:59.000Z',
    ])
    expect(filters.archivedRange.map((d) => d.toISOString())).toEqual([
      '2026-03-01T00:00:00.000Z',
      '2026-03-31T00:00:00.000Z',
    ])
  })

  it('queryToFilters 忽略非法数字、非法状态、非法日期与不完整范围', () => {
    const filters = queryToFilters({
      policy_number_mode: 'regex',
      product_id: 'abc',
      registered_by: '-1',
      status: 'unknown,weird',
      registered_from: '2026-01-01',
      registered_to: 'not-a-date',
      archived_from: 'bad',
    })

    expect(filters.policy_number_mode).toBe('exact')
    expect(filters.product_id).toBeNull()
    expect(filters.registered_by).toBeNull()
    expect(filters.status).toEqual([])
    expect(filters.registeredRange).toBeNull()
    expect(filters.archivedRange).toBeNull()
  })

  it('filtersToQuery 与 queryToFilters 可往返', () => {
    const original = createDefaultFilters()
    original.policy_number = 'P-0003'
    original.policy_number_mode = 'fuzzy'
    original.contract_name = '合同'
    original.product_id = 2
    original.policyholder_name = '张三'
    original.insured_name = '李四'
    original.id_number = 'E12345678'
    original.status = ['voided', 'archived']
    original.registered_by = 9
    original.archivedRange = [
      new Date('2026-03-01T00:00:00Z'),
      new Date('2026-03-31T23:59:59Z'),
    ]

    const query = filtersToQuery(original)
    const parsed = queryToFilters(query)

    expect(filtersToQuery(parsed)).toEqual(query)
  })

  it('queryToPagination 默认值、合法值与非法值回退', () => {
    expect(queryToPagination({})).toEqual({
      page: 1,
      pageSize: 20,
      sortBy: 'registered_at',
      sortOrder: 'desc',
    })
    expect(
      queryToPagination({
        page: '3',
        page_size: '50',
        sort_by: 'archived_at',
        sort_order: 'asc',
      }),
    ).toEqual({ page: 3, pageSize: 50, sortBy: 'archived_at', sortOrder: 'asc' })
    expect(
      queryToPagination({
        page: '0',
        page_size: '101',
        sort_by: 'contract_name',
        sort_order: 'up',
      }),
    ).toEqual({ page: 1, pageSize: 20, sortBy: 'registered_at', sortOrder: 'desc' })
    expect(queryToPagination({ page: 'abc', page_size: 'x' }).page).toBe(1)
  })

  it('buildRouteQuery 省略默认分页与默认排序，非默认写入', () => {
    const filters = createDefaultFilters()
    filters.status = ['archived']

    expect(
      buildRouteQuery(filters, {
        page: 1,
        pageSize: 20,
        sortBy: 'registered_at',
        sortOrder: 'desc',
      }),
    ).toEqual({ status: 'archived' })

    expect(
      buildRouteQuery(filters, {
        page: 2,
        pageSize: 50,
        sortBy: 'archived_at',
        sortOrder: 'asc',
      }),
    ).toEqual({
      status: 'archived',
      page: '2',
      page_size: '50',
      sort_by: 'archived_at',
      sort_order: 'asc',
    })
  })

  it('buildListParams 合并筛选与分页排序参数', () => {
    const filters = createDefaultFilters()
    filters.policy_number = 'P-0001'
    filters.product_id = 1

    expect(
      buildListParams(filters, {
        page: 2,
        pageSize: 10,
        sortBy: 'registered_at',
        sortOrder: 'asc',
      }),
    ).toEqual({
      policy_number: 'P-0001',
      product_id: '1',
      page: 2,
      page_size: 10,
      sort_by: 'registered_at',
      sort_order: 'asc',
    })
  })
})
