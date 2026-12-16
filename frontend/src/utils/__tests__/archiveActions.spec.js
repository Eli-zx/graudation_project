import { describe, expect, it } from 'vitest'
import { ARCHIVE_STATUS_ACTIONS } from '@/utils/constants'
import { buildStatusPayload } from '@/utils/archiveActions'

describe('archiveActions 状态流转请求体', () => {
  it('从按钮配置对象提取 action 枚举值（回归：不得把整个配置对象发给后端）', () => {
    const archiveAction = ARCHIVE_STATUS_ACTIONS.pending_archive[0]
    expect(archiveAction).toMatchObject({ action: 'archive', needReason: false })

    const payload = buildStatusPayload(archiveAction, undefined)

    expect(payload).toEqual({ action: 'archive' })
    expect(typeof payload.action).toBe('string')
  })

  it('需要原因的动作携带 trim 后原因', () => {
    const actionConfig = ARCHIVE_STATUS_ACTIONS.pending_archive.find(
      (item) => item.action === 'return_correction',
    )

    expect(buildStatusPayload(actionConfig, '  资料不全  ')).toEqual({
      action: 'return_correction',
      reason: '资料不全',
    })
  })

  it('空原因不写入 payload', () => {
    const actionConfig = ARCHIVE_STATUS_ACTIONS.pending_archive[0]
    expect(buildStatusPayload(actionConfig, '')).toEqual({ action: 'archive' })
    expect(buildStatusPayload(actionConfig, '   ')).toEqual({ action: 'archive' })
    expect(buildStatusPayload(actionConfig, null)).toEqual({ action: 'archive' })
  })
})
