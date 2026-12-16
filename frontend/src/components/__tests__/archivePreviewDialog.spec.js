import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

vi.mock('@/api/archives', () => ({
  previewArchive: vi.fn(),
  downloadArchive: vi.fn(),
}))

import * as archivesApi from '@/api/archives'
import ArchivePreviewDialog from '@/components/ArchivePreviewDialog.vue'

const ARCHIVE = {
  id: 7,
  contract_name: '主合同',
  file_ext: 'pdf',
  original_filename: 'contract.pdf',
}

describe('ArchivePreviewDialog', () => {
  let createUrlSpy
  let revokeUrlSpy
  let clickSpy

  beforeEach(() => {
    vi.clearAllMocks()
    createUrlSpy = vi.fn(() => 'blob:preview-url')
    revokeUrlSpy = vi.fn()
    URL.createObjectURL = createUrlSpy
    URL.revokeObjectURL = revokeUrlSpy
    clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {})
  })

  afterEach(() => {
    clickSpy.mockRestore()
  })

  it('打开时获取 blob 并在 iframe 中展示 PDF，关闭时释放 URL', async () => {
    const blob = new Blob(['%PDF-1.4'], { type: 'application/pdf' })
    archivesApi.previewArchive.mockResolvedValue({
      data: blob,
      headers: { 'content-type': 'application/pdf' },
    })

    const wrapper = mount(ArchivePreviewDialog, {
      props: { modelValue: true, archive: ARCHIVE },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(archivesApi.previewArchive).toHaveBeenCalledWith(7)
    expect(createUrlSpy).toHaveBeenCalledWith(blob)
    const iframe = wrapper.find('iframe')
    expect(iframe.exists()).toBe(true)
    expect(iframe.attributes('src')).toBe('blob:preview-url')
    expect(wrapper.text()).toContain('主合同')

    await wrapper.setProps({ modelValue: false })
    await flushPromises()
    expect(revokeUrlSpy).toHaveBeenCalledWith('blob:preview-url')
  })

  it('图片类型使用 img 展示', async () => {
    const blob = new Blob(['png'], { type: 'image/png' })
    archivesApi.previewArchive.mockResolvedValue({
      data: blob,
      headers: { 'content-type': 'image/png' },
    })

    const wrapper = mount(ArchivePreviewDialog, {
      props: { modelValue: true, archive: { ...ARCHIVE, file_ext: 'png' } },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const image = wrapper.find('img')
    expect(image.exists()).toBe(true)
    expect(image.attributes('src')).toBe('blob:preview-url')
  })

  it('OFD 转换失败（422）时展示提示与下载原文件按钮并可下载', async () => {
    const error = Object.assign(new Error('OFD 预览转换失败，请下载原文件查看'), {
      code: 'OFD_PREVIEW_FAILED',
      status: 422,
    })
    archivesApi.previewArchive.mockRejectedValue(error)
    archivesApi.downloadArchive.mockResolvedValue({
      data: new Blob(['ofd']),
      headers: { 'content-type': 'application/ofd' },
    })

    const wrapper = mount(ArchivePreviewDialog, {
      props: { modelValue: true, archive: { ...ARCHIVE, file_ext: 'ofd' } },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('OFD 预览转换失败，请下载原文件查看')
    const downloadButton = wrapper
      .findAll('button')
      .find((button) => button.text().includes('下载原文件'))
    expect(downloadButton).toBeTruthy()

    await downloadButton.trigger('click')
    await flushPromises()

    expect(archivesApi.downloadArchive).toHaveBeenCalledWith(7)
    expect(createUrlSpy).toHaveBeenCalled()
    expect(revokeUrlSpy).toHaveBeenCalled()
  })
})
