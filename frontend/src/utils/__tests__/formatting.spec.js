import { describe, expect, it } from 'vitest'
import {
  extractErrorMessage,
  formatDate,
  formatDateTime,
  formatFileSize,
} from '@/utils/formatting'

describe('formatting 工具', () => {
  it('formatDateTime 按本地时区格式化 ISO 时间', () => {
    expect(formatDateTime('2026-01-15T10:00:00Z')).toBe('2026-01-15 18:00:00')
    expect(formatDateTime('2026-12-31T20:30:00Z')).toBe('2027-01-01 04:30:00')
  })

  it('formatDateTime 空值与非法值返回 fallback', () => {
    expect(formatDateTime(null)).toBe('')
    expect(formatDateTime('')).toBe('')
    expect(formatDateTime('not-a-date', '-')).toBe('-')
  })

  it('formatDate 格式化日期', () => {
    expect(formatDate('2026-01-15T10:00:00Z')).toBe('2026-01-15')
    expect(formatDate(null, '暂无')).toBe('暂无')
  })

  it('formatFileSize 规则：<1024KB 显示 KB，否则 MB 两位小数', () => {
    expect(formatFileSize(2048)).toBe('2.0 KB')
    expect(formatFileSize(1500)).toBe('1.5 KB')
    expect(formatFileSize(512)).toBe('0.5 KB')
    expect(formatFileSize(1024 * 1024)).toBe('1.00 MB')
    expect(formatFileSize(1572864)).toBe('1.50 MB')
    expect(formatFileSize(20 * 1024 * 1024)).toBe('20.00 MB')
  })

  it('formatFileSize 非法或非正数返回 0.0 KB', () => {
    expect(formatFileSize(0)).toBe('0.0 KB')
    expect(formatFileSize(-10)).toBe('0.0 KB')
    expect(formatFileSize(null)).toBe('0.0 KB')
    expect(formatFileSize('abc')).toBe('0.0 KB')
  })

  it('extractErrorMessage 优先使用 error.message', () => {
    expect(extractErrorMessage({ message: '用户名或密码错误' })).toBe('用户名或密码错误')
    expect(extractErrorMessage(new Error('boom'))).toBe('boom')
    expect(extractErrorMessage(null, '默认失败')).toBe('默认失败')
    expect(extractErrorMessage({}, '默认失败')).toBe('默认失败')
  })
})
