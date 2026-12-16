import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ArchiveStatusTag from '@/components/ArchiveStatusTag.vue'
import CategoryTag from '@/components/CategoryTag.vue'
import { ARCHIVE_STATUS, FILE_CATEGORY } from '@/utils/constants'

describe('ArchiveStatusTag', () => {
  it.each(Object.entries(ARCHIVE_STATUS))(
    '状态 %s 渲染中文标签与对应 tag 类型',
    (status, meta) => {
      const wrapper = mount(ArchiveStatusTag, {
        props: { status },
        global: { plugins: [ElementPlus] },
      })

      expect(wrapper.text()).toBe(meta.label)
      expect(wrapper.find('.el-tag').classes()).toContain(`el-tag--${meta.tagType}`)
    },
  )

  it('未知状态回退为 info 标签并显示原值', () => {
    const wrapper = mount(ArchiveStatusTag, {
      props: { status: 'unknown_status' },
      global: { plugins: [ElementPlus] },
    })

    expect(wrapper.text()).toBe('unknown_status')
    expect(wrapper.find('.el-tag').classes()).toContain('el-tag--info')
  })
})

describe('CategoryTag', () => {
  it.each(Object.entries(FILE_CATEGORY))('文件类别 %s 渲染中文名称', (category, meta) => {
    const wrapper = mount(CategoryTag, {
      props: { category },
      global: { plugins: [ElementPlus] },
    })

    expect(wrapper.text()).toBe(meta.label)
  })
})
