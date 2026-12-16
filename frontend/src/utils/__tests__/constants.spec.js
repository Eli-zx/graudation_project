import { describe, expect, it } from 'vitest'
import {
  ARCHIVE_STATUS,
  ARCHIVE_STATUS_ACTIONS,
  ARCHIVE_STATUS_OPTIONS,
  AUDIT_ACTIONS,
  AUDIT_ACTION_OPTIONS,
  AUDIT_RESOURCE_OPTIONS,
  AUDIT_RESOURCE_TYPES,
  AUDIT_RESULTS,
  CHART_COLORS,
  FILE_CATEGORY,
  FILE_CATEGORY_OPTIONS,
  ID_TYPES,
  ID_TYPE_OPTIONS,
  PAGE_SIZES,
  TOKEN_KEY,
  USER_STATUS,
  USER_STATUS_OPTIONS,
} from '@/utils/constants'

describe('constants 与后端枚举保持一致', () => {
  it('token 键名', () => {
    expect(TOKEN_KEY).toBe('ica_token')
  })

  it('归档状态标签与 tag 类型', () => {
    expect(ARCHIVE_STATUS).toEqual({
      pending_archive: { label: '待归档', tagType: 'warning' },
      pending_correction: { label: '待补正', tagType: 'danger' },
      archived: { label: '已归档', tagType: 'success' },
      voided: { label: '已作废', tagType: 'info' },
    })
    expect(ARCHIVE_STATUS_OPTIONS.map((item) => item.value)).toEqual([
      'pending_archive',
      'pending_correction',
      'archived',
      'voided',
    ])
    expect(ARCHIVE_STATUS_OPTIONS.every((item) => typeof item.label === 'string')).toBe(true)
  })

  it('文件类别与证件类型', () => {
    expect(Object.keys(FILE_CATEGORY)).toEqual([
      'main_contract',
      'endorsement',
      'attachment',
      'image',
    ])
    expect(FILE_CATEGORY_OPTIONS.map((item) => item.label)).toEqual([
      '主合同',
      '批单',
      '附件',
      '影像件',
    ])
    expect(Object.keys(ID_TYPES)).toEqual([
      'id_card',
      'passport',
      'credit_code',
      'other',
    ])
    expect(ID_TYPE_OPTIONS.map((item) => item.label)).toEqual([
      '身份证',
      '护照',
      '统一社会信用代码',
      '其他',
    ])
  })

  it('用户状态', () => {
    expect(Object.keys(USER_STATUS)).toEqual(['pending', 'active', 'disabled'])
    expect(USER_STATUS_OPTIONS.map((item) => item.label)).toEqual([
      '待审核',
      '启用',
      '停用',
    ])
  })

  it('状态机按钮配置与后端合法流转一致', () => {
    const summary = Object.fromEntries(
      Object.entries(ARCHIVE_STATUS_ACTIONS).map(([status, actions]) => [
        status,
        actions.map((item) => item.action),
      ]),
    )
    expect(summary).toEqual({
      pending_archive: ['archive', 'return_correction', 'void'],
      pending_correction: ['resubmit', 'void'],
      archived: ['return_to_pending', 'void'],
      voided: [],
    })
    const needReasonActions = []
    for (const actions of Object.values(ARCHIVE_STATUS_ACTIONS)) {
      for (const item of actions) {
        expect(typeof item.label).toBe('string')
        expect(item.label.length).toBeGreaterThan(0)
        expect(typeof item.confirmText).toBe('string')
        if (item.needReason) needReasonActions.push(item.action)
      }
    }
    expect(new Set(needReasonActions)).toEqual(
      new Set(['return_correction', 'return_to_pending', 'void']),
    )
    for (const actions of Object.values(ARCHIVE_STATUS_ACTIONS)) {
      for (const item of actions) {
        if (['archive', 'resubmit'].includes(item.action)) {
          expect(item.needReason).toBe(false)
        }
      }
    }
  })

  it('审计动作覆盖后端全部动作', () => {
    expect(Object.keys(AUDIT_ACTIONS).sort()).toEqual(
      [
        'register',
        'login_success',
        'login_failure',
        'password_change',
        'user_create',
        'user_update',
        'user_approve',
        'user_reset_password',
        'role_permissions_update',
        'product_create',
        'product_update',
        'product_status',
        'policy_register',
        'policy_update',
        'archive_upload',
        'archive_update',
        'archive_status',
        'archive_delete',
        'file_preview',
        'file_download',
        'stats_export',
      ].sort(),
    )
    expect(AUDIT_ACTION_OPTIONS).toHaveLength(21)
    expect(Object.keys(AUDIT_RESOURCE_TYPES).sort()).toEqual(
      ['auth', 'user', 'role', 'product', 'policy', 'archive', 'file', 'customer'].sort(),
    )
    expect(AUDIT_RESOURCE_OPTIONS).toHaveLength(8)
    expect(AUDIT_RESULTS).toEqual({ success: '成功', failure: '失败' })
  })

  it('图表配色与分页配置', () => {
    expect(CHART_COLORS.length).toBeGreaterThanOrEqual(4)
    expect(new Set(CHART_COLORS).size).toBe(CHART_COLORS.length)
    expect(PAGE_SIZES).toEqual([10, 20, 50, 100])
  })
})
