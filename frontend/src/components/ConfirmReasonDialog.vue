<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="460px"
    @update:model-value="handleVisibleChange"
  >
    <div class="reason-tip">
      请填写{{ actionLabel }}原因（必填）
    </div>
    <el-input
      v-model="reason"
      type="textarea"
      :rows="4"
      maxlength="500"
      show-word-limit
      placeholder="请输入原因"
    />
    <div
      v-if="errorMessage"
      class="reason-error"
    >
      {{ errorMessage }}
    </div>
    <template #footer>
      <el-button @click="handleCancel">
        取消
      </el-button>
      <el-button
        type="primary"
        :loading="loading"
        @click="handleConfirm"
      >
        {{ actionLabel }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: '请填写原因' },
  actionLabel: { type: String, default: '确认' },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'confirm'])

const reason = ref('')
const errorMessage = ref('')

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) {
      reason.value = ''
      errorMessage.value = ''
    }
  },
)

function handleVisibleChange(value) {
  emit('update:modelValue', value)
}

function handleCancel() {
  emit('update:modelValue', false)
}

function handleConfirm() {
  const trimmed = reason.value.trim()
  if (!trimmed) {
    errorMessage.value = '请填写原因'
    return
  }
  errorMessage.value = ''
  emit('confirm', trimmed)
}
</script>

<style scoped>
.reason-tip {
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--text-2);
}
.reason-error {
  margin-top: 6px;
  font-size: 12px;
  color: #f56c6c;
}
</style>
