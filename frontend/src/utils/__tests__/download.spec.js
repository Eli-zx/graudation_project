import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { openBlobPreview, saveBlob } from '@/utils/download'

describe('download 工具', () => {
  let createUrlSpy
  let revokeUrlSpy
  let clickSpy

  beforeEach(() => {
    createUrlSpy = vi.fn(() => 'blob:mock-url')
    revokeUrlSpy = vi.fn()
    URL.createObjectURL = createUrlSpy
    URL.revokeObjectURL = revokeUrlSpy
    clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {})
  })

  afterEach(() => {
    clickSpy.mockRestore()
    vi.restoreAllMocks()
    delete URL.createObjectURL
    delete URL.revokeObjectURL
  })

  it('saveBlob 创建对象 URL、触发下载并释放对象 URL', () => {
    const blob = new Blob(['pdf-content'])

    saveBlob(blob, '合同.pdf')

    expect(createUrlSpy).toHaveBeenCalledWith(blob)
    expect(clickSpy).toHaveBeenCalledTimes(1)
    expect(revokeUrlSpy).toHaveBeenCalledWith('blob:mock-url')
    expect(document.querySelectorAll('a')).toHaveLength(0)
  })

  it('saveBlob 未提供文件名时使用默认名称', () => {
    saveBlob(new Blob(['x']))

    expect(clickSpy).toHaveBeenCalledTimes(1)
    expect(revokeUrlSpy).toHaveBeenCalledTimes(1)
  })

  it('openBlobPreview 返回对象 URL 供调用方在关闭时 revoke', () => {
    const blob = new Blob(['img'])

    const url = openBlobPreview(blob)

    expect(url).toBe('blob:mock-url')
    expect(createUrlSpy).toHaveBeenCalledWith(blob)
    expect(revokeUrlSpy).not.toHaveBeenCalled()
  })
})
