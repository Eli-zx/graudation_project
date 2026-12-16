<template>
  <el-dialog
    :model-value="modelValue"
    :title="dialogTitle"
    width="80%"
    top="5vh"
    @update:model-value="handleVisibleChange"
  >
    <div
      v-loading="loading"
      class="preview-body"
    >
      <el-empty
        v-if="errorMessage"
        :description="errorMessage"
      >
        <el-button
          type="primary"
          :loading="downloading"
          @click="handleDownload"
        >
          下载原文件
        </el-button>
      </el-empty>
      <iframe
        v-else-if="previewKind === 'pdf' && previewUrl"
        :src="previewUrl"
        class="preview-frame"
        title="合同文件预览"
      />
      <img
        v-else-if="previewKind === 'image' && previewUrl"
        :src="previewUrl"
        class="preview-image"
        alt="合同影像预览"
      >
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { downloadArchive, previewArchive } from '@/api/archives'
import { extractErrorMessage } from '@/utils/formatting'
import { saveBlob } from '@/utils/download'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  archive: { type: Object, default: null },
})

const emit = defineEmits(['update:modelValue'])

const loading = ref(false)
const downloading = ref(false)
const errorMessage = ref('')
const previewUrl = ref('')
const previewKind = ref('')

const dialogTitle = computed(() => props.archive?.contract_name || '在线预览')

function revokePreviewUrl() {
  if (previewUrl.value) {
    URL.revokeObjectURL(previewUrl.value)
    previewUrl.value = ''
  }
  previewKind.value = ''
}

function handleVisibleChange(value) {
  emit('update:modelValue', value)
}

async function loadPreview() {
  revokePreviewUrl()
  errorMessage.value = ''
  if (!props.archive?.id) return
  loading.value = true
  try {
    const response = await previewArchive(props.archive.id)
    const blob = response.data
    const contentType = (
      response.headers?.['content-type'] ||
      blob?.type ||
      ''
    ).toLowerCase()
    previewKind.value = contentType.includes('pdf') ? 'pdf' : 'image'
    previewUrl.value = URL.createObjectURL(blob)
  } catch (error) {
    errorMessage.value =
      error?.message ||
      extractErrorMessage(error, '预览失败，请下载原文件查看')
  } finally {
    loading.value = false
  }
}

async function handleDownload() {
  if (!props.archive?.id) return
  downloading.value = true
  try {
    const response = await downloadArchive(props.archive.id)
    saveBlob(response.data, props.archive.original_filename || 'download')
  } catch (error) {
    ElMessage.error(extractErrorMessage(error, '下载失败'))
  } finally {
    downloading.value = false
  }
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) {
      loadPreview()
    } else {
      revokePreviewUrl()
      errorMessage.value = ''
    }
  },
  { immediate: true },
)

onBeforeUnmount(revokePreviewUrl)
</script>

<style scoped>
.preview-body {
  min-height: 60vh;
  display: flex;
  align-items: center;
  justify-content: center;
}
.preview-frame {
  width: 100%;
  height: 72vh;
  border: none;
}
.preview-image {
  max-width: 100%;
  max-height: 72vh;
  object-fit: contain;
}
</style>
