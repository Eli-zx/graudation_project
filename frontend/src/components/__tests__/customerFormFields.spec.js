import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

vi.mock('@/api/customers', () => ({
  searchCustomers: vi.fn(),
}))

import CustomerFormFields from '@/components/CustomerFormFields.vue'

function mountFields(modelValue) {
  return mount(CustomerFormFields, {
    props: { modelValue, label: '投保人' },
    global: { plugins: [ElementPlus] },
  })
}

describe('CustomerFormFields', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('默认新建模式，输入姓名后 emit 新客户结构', async () => {
    const wrapper = mountFields({})
    expect(wrapper.text()).toContain('投保人')
    expect(wrapper.text()).toContain('新建客户')

    await wrapper.find('input[placeholder="请输入客户姓名"]').setValue('张三')

    const emitted = wrapper.emitted('update:modelValue')
    expect(emitted).toBeTruthy()
    expect(emitted[emitted.length - 1][0]).toEqual({
      name: '张三',
      id_type: 'id_card',
      id_number: '',
      phone: null,
    })
  })

  it('已有 customer_id 时进入选择已有客户模式', () => {
    const wrapper = mountFields({ customer_id: 5 })

    expect(wrapper.find('.customer-select').exists()).toBe(true)
    expect(wrapper.find('input[placeholder="请输入客户姓名"]').exists()).toBe(false)
  })

  it('新建模式填写证件号码与电话时一并 emit', async () => {
    const wrapper = mountFields({})
    await wrapper.find('input[placeholder="请输入客户姓名"]').setValue('李四')
    await wrapper.find('input[placeholder="请输入证件号码"]').setValue('E12345678')
    await wrapper.find('input[placeholder="请输入联系电话（选填）"]').setValue('13800000000')

    const emitted = wrapper.emitted('update:modelValue')
    expect(emitted[emitted.length - 1][0]).toEqual({
      name: '李四',
      id_type: 'id_card',
      id_number: 'E12345678',
      phone: '13800000000',
    })
  })
})
