<template>
  <div class="customer-fields">
    <div class="section-title">
      {{ label }}
    </div>
    <el-radio-group
      v-model="mode"
      class="mode-switch"
      @change="handleModeChange"
    >
      <el-radio value="existing">
        选择已有客户
      </el-radio>
      <el-radio value="new">
        新建客户
      </el-radio>
    </el-radio-group>

    <template v-if="mode === 'existing'">
      <div class="existing-row">
        <el-select
          v-model="existingIdType"
          placeholder="证件类型（按证件号搜索时选择）"
          clearable
          class="id-type-select"
        >
          <el-option
            v-for="item in ID_TYPE_OPTIONS"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
        <el-select
          v-model="selectedCustomerId"
          filterable
          remote
          clearable
          reserve-keyword
          :remote-method="remoteSearch"
          :loading="searching"
          placeholder="输入姓名关键字或完整证件号搜索"
          class="customer-select"
          @change="handleSelectCustomer"
        >
          <el-option
            v-for="customer in searchResults"
            :key="customer.id"
            :label="customerLabel(customer)"
            :value="customer.id"
          />
        </el-select>
      </div>
    </template>

    <template v-else>
      <div class="new-row">
        <el-form-item label="姓名">
          <el-input
            v-model="form.name"
            placeholder="请输入客户姓名"
            maxlength="100"
            @input="emitNewForm"
          />
        </el-form-item>
        <el-form-item label="证件类型">
          <el-select
            v-model="form.id_type"
            placeholder="请选择证件类型"
            class="id-type-select"
            @change="emitNewForm"
          >
            <el-option
              v-for="item in ID_TYPE_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="证件号码">
          <el-input
            v-model="form.id_number"
            placeholder="请输入证件号码"
            maxlength="64"
            @input="emitNewForm"
          />
        </el-form-item>
        <el-form-item label="联系电话（选填）">
          <el-input
            v-model="form.phone"
            placeholder="请输入联系电话（选填）"
            maxlength="20"
            @input="emitNewForm"
          />
        </el-form-item>
      </div>
    </template>
  </div>
</template>

<script setup>
import { reactive, ref, watch } from 'vue'
import { searchCustomers } from '@/api/customers'
import { ID_TYPES, ID_TYPE_OPTIONS } from '@/utils/constants'

const props = defineProps({
  modelValue: { type: Object, default: () => ({}) },
  label: { type: String, default: '客户信息' },
})

const emit = defineEmits(['update:modelValue'])

const mode = ref(props.modelValue?.customer_id ? 'existing' : 'new')
const existingIdType = ref('')
const selectedCustomerId = ref(props.modelValue?.customer_id ?? null)
const searchResults = ref([])
const searching = ref(false)
const form = reactive({
  name: props.modelValue?.name || '',
  id_type: props.modelValue?.id_type || 'id_card',
  id_number: props.modelValue?.id_number || '',
  phone: props.modelValue?.phone || '',
})

watch(
  () => props.modelValue,
  (value) => {
    if (!value) return
    if (value.customer_id) {
      mode.value = 'existing'
      selectedCustomerId.value = value.customer_id
    } else if (value.name || value.id_number) {
      mode.value = 'new'
      form.name = value.name || ''
      form.id_type = value.id_type || 'id_card'
      form.id_number = value.id_number || ''
      form.phone = value.phone || ''
    }
  },
)

function customerLabel(customer) {
  const typeLabel = ID_TYPES[customer.id_type]?.label || customer.id_type
  return `${customer.name}（${typeLabel} ${customer.id_number_masked}）`
}

async function remoteSearch(query) {
  const keyword = (query || '').trim()
  if (!keyword) {
    searchResults.value = []
    return
  }
  searching.value = true
  try {
    const params =
      existingIdType.value && keyword.length >= 4
        ? { id_type: existingIdType.value, id_number: keyword }
        : { keyword }
    const data = await searchCustomers(params)
    searchResults.value = Array.isArray(data) ? data : []
  } catch {
    searchResults.value = []
  } finally {
    searching.value = false
  }
}

function handleSelectCustomer(value) {
  const selected = searchResults.value.find((item) => item.id === value)
  if (selected) {
    emit('update:modelValue', {
      customer_id: selected.id,
      name: selected.name,
      id_type: selected.id_type,
      id_number_masked: selected.id_number_masked,
    })
  } else {
    emit('update:modelValue', { customer_id: null })
  }
}

function emitNewForm() {
  emit('update:modelValue', {
    name: form.name.trim(),
    id_type: form.id_type,
    id_number: form.id_number.trim(),
    phone: form.phone.trim() || null,
  })
}

function handleModeChange(value) {
  if (value === 'existing') {
    emit('update:modelValue', { customer_id: selectedCustomerId.value || null })
  } else {
    emitNewForm()
  }
}
</script>

<style scoped>
.customer-fields {
  padding: 12px 0;
}
.section-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
  margin-bottom: 10px;
}
.mode-switch {
  margin-bottom: 12px;
}
.existing-row {
  display: flex;
  gap: 12px;
  align-items: center;
}
.id-type-select {
  width: 220px;
}
.customer-select {
  flex: 1;
  min-width: 260px;
}
.new-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 16px;
}
</style>
