import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import ElementPlus from 'element-plus'
import ConfirmReasonDialog from '@/components/ConfirmReasonDialog.vue'

function mountDialog() {
  return mount(ConfirmReasonDialog, {
    props: {
      modelValue: true,
      title: '退回补正',
      actionLabel: '退回补正',
      loading: false,
    },
    global: { plugins: [ElementPlus] },
  })
}

function findButton(wrapper, text) {
  return wrapper.findAll('button').find((button) => button.text().includes(text))
}

describe('ConfirmReasonDialog', () => {
  it('原因为空或全空白时阻止提交并提示', async () => {
    const wrapper = mountDialog()
    await nextTick()

    await findButton(wrapper, '退回补正').trigger('click')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    expect(wrapper.text()).toContain('请填写原因')

    await wrapper.find('textarea').setValue('   ')
    await findButton(wrapper, '退回补正').trigger('click')
    expect(wrapper.emitted('confirm')).toBeUndefined()
    expect(wrapper.text()).toContain('请填写原因')
  })

  it('填写原因后点击确认 emit confirm（去首尾空白）', async () => {
    const wrapper = mountDialog()
    await nextTick()

    await wrapper.find('textarea').setValue('  资料不全  ')
    await findButton(wrapper, '退回补正').trigger('click')

    expect(wrapper.emitted('confirm')).toEqual([['资料不全']])
  })

  it('点击取消 emit update:modelValue false', async () => {
    const wrapper = mountDialog()
    await nextTick()

    await findButton(wrapper, '取消').trigger('click')

    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    expect(wrapper.emitted('confirm')).toBeUndefined()
  })

  it('重新打开时清空上次输入与错误提示', async () => {
    const wrapper = mountDialog()
    await nextTick()
    await findButton(wrapper, '退回补正').trigger('click')
    expect(wrapper.text()).toContain('请填写原因')

    await wrapper.setProps({ modelValue: false })
    await wrapper.setProps({ modelValue: true })
    await nextTick()

    expect(wrapper.find('textarea').element.value).toBe('')
    expect(wrapper.text()).not.toContain('请填写原因')
  })
})
