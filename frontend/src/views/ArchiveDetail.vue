<template>
  <div
    v-loading="loading"
    class="archive-detail-page"
  >
    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      :closable="false"
      class="detail-alert"
    >
      <template #default>
        <el-button
          size="small"
          @click="goBack"
        >
          返回档案列表
        </el-button>
      </template>
    </el-alert>

    <template v-if="detail">
      <el-card
        shadow="never"
        class="detail-card"
      >
        <template #header>
          <div class="card-header">
            <div class="header-title">
              <span>档案信息</span>
              <ArchiveStatusTag :status="detail.status" />
            </div>
            <div class="header-actions">
              <el-button
                v-perm="'file:preview'"
                @click="previewVisible = true"
              >
                预览
              </el-button>
              <el-button
                v-perm="'file:download'"
                @click="handleDownload"
              >
                下载
              </el-button>
              <el-button
                v-if="canEdit"
                v-perm="'archive:update'"
                @click="openEditDialog"
              >
                编辑
              </el-button>
              <el-button
                v-for="action in statusActions"
                :key="action.action"
                v-perm="'archive:status'"
                :type="action.action === 'void' ? 'danger' : 'primary'"
                plain
                @click="handleStatusAction(action)"
              >
                {{ action.label }}
              </el-button>
              <el-button
                v-if="canDelete"
                v-perm="'archive:delete'"
                type="danger"
                @click="handleDelete"
              >
                删除
              </el-button>
            </div>
          </div>
        </template>

        <el-descriptions
          :column="2"
          border
        >
          <el-descriptions-item label="合同名称">
            {{ detail.contract_name }}
          </el-descriptions-item>
          <el-descriptions-item label="文件类别">
            <CategoryTag :category="detail.category" />
          </el-descriptions-item>
          <el-descriptions-item label="原始文件名">
            {{ detail.original_filename }}
          </el-descriptions-item>
          <el-descriptions-item label="格式">
            {{ detail.file_ext.toUpperCase() }}
          </el-descriptions-item>
          <el-descriptions-item label="文件大小">
            {{ formatFileSize(detail.file_size) }}
          </el-descriptions-item>
          <el-descriptions-item label="SHA-256">
            <span class="sha-text">{{ detail.sha256 }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="登记人">
            {{ detail.registered_by_name || detail.registered_by }}
          </el-descriptions-item>
          <el-descriptions-item label="登记时间">
            {{ formatDateTime(detail.registered_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="归档时间">
            {{ formatDateTime(detail.archived_at, '—') }}
          </el-descriptions-item>
          <el-descriptions-item label="备注">
            {{ detail.remark || '—' }}
          </el-descriptions-item>
        </el-descriptions>
      </el-card>

      <el-card
        shadow="never"
        class="detail-card"
      >
        <template #header>
          <span class="section-title">保单与客户信息</span>
        </template>
        <el-descriptions
          :column="2"
          border
        >
          <el-descriptions-item label="保单编号">
            {{ detail.policy.policy_number }}
          </el-descriptions-item>
          <el-descriptions-item label="险种">
            {{ detail.product.name }}（{{ detail.product.code }}）
          </el-descriptions-item>
          <el-descriptions-item label="合同生效日">
            {{ detail.policy.effective_date }}
          </el-descriptions-item>
          <el-descriptions-item label="合同终止日">
            {{ detail.policy.expiry_date }}
          </el-descriptions-item>
          <el-descriptions-item label="投保人">
            {{ detail.policyholder.name }}（{{ idTypeLabel(detail.policyholder.id_type) }}
            {{ detail.policyholder.id_number_masked }}）
          </el-descriptions-item>
          <el-descriptions-item label="投保人电话">
            {{ detail.policyholder.phone || '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="被保险人">
            {{ detail.insured.name }}（{{ idTypeLabel(detail.insured.id_type) }}
            {{ detail.insured.id_number_masked }}）
          </el-descriptions-item>
          <el-descriptions-item label="被保险人电话">
            {{ detail.insured.phone || '—' }}
          </el-descriptions-item>
        </el-descriptions>
      </el-card>

      <el-card
        shadow="never"
        class="detail-card"
      >
        <template #header>
          <span class="section-title">状态流转记录</span>
        </template>
        <el-timeline v-if="detail.status_logs.length > 0">
          <el-timeline-item
            v-for="log in detail.status_logs"
            :key="log.id"
            :timestamp="formatDateTime(log.created_at)"
            placement="top"
            type="primary"
          >
            <div class="timeline-line">
              <strong>{{ actionLabel(log.action) }}</strong>
              <span class="timeline-status">
                {{ statusLabel(log.from_status) }} → {{ statusLabel(log.to_status) }}
              </span>
              <span class="timeline-operator">
                操作人：{{ log.operator_name || log.operator_id }}
              </span>
            </div>
            <div
              v-if="log.reason"
              class="timeline-reason"
            >
              原因：{{ log.reason }}
            </div>
          </el-timeline-item>
        </el-timeline>
        <el-empty
          v-else
          description="暂无状态流转记录"
        />
      </el-card>

      <ArchivePreviewDialog
        v-model="previewVisible"
        :archive="detail"
      />

      <el-dialog
        v-model="editVisible"
        title="编辑档案信息"
        width="480px"
      >
        <el-form
          ref="editFormRef"
          :model="editForm"
          :rules="editRules"
          label-width="90px"
        >
          <el-form-item
            label="合同名称"
            prop="contract_name"
          >
            <el-input
              v-model="editForm.contract_name"
              maxlength="200"
              show-word-limit
            />
          </el-form-item>
          <el-form-item
            label="文件类别"
            prop="category"
          >
            <el-select
              v-model="editForm.category"
              class="full-width"
            >
              <el-option
                v-for="item in FILE_CATEGORY_OPTIONS"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item
            label="备注"
            prop="remark"
          >
            <el-input
              v-model="editForm.remark"
              type="textarea"
              :rows="3"
              maxlength="500"
              show-word-limit
            />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="editVisible = false">
            取消
          </el-button>
          <el-button
            type="primary"
            :loading="editSubmitting"
            @click="submitEdit"
          >
            保存
          </el-button>
        </template>
      </el-dialog>

      <ConfirmReasonDialog
        v-model="reasonVisible"
        :title="reasonTitle"
        :action-label="reasonAction?.label || '确认'"
        :loading="statusSubmitting"
        @confirm="submitReasonStatus"
      />
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  changeStatus,
  deleteArchive,
  downloadArchive,
  getArchive,
  updateArchive,
} from '@/api/archives'
import ArchivePreviewDialog from '@/components/ArchivePreviewDialog.vue'
import ArchiveStatusTag from '@/components/ArchiveStatusTag.vue'
import CategoryTag from '@/components/CategoryTag.vue'
import ConfirmReasonDialog from '@/components/ConfirmReasonDialog.vue'
import {
  ARCHIVE_ACTION_LABELS,
  ARCHIVE_STATUS,
  ARCHIVE_STATUS_ACTIONS,
  FILE_CATEGORY_OPTIONS,
  ID_TYPES,
} from '@/utils/constants'
import { saveBlob } from '@/utils/download'
import { buildStatusPayload } from '@/utils/archiveActions'
import { extractErrorMessage, formatDateTime, formatFileSize } from '@/utils/formatting'

const EDITABLE_STATUSES = ['pending_archive', 'pending_correction']
const DELETABLE_STATUSES = ['pending_archive', 'pending_correction']

const route = useRoute()
const router = useRouter()

const loading = ref(false)
const errorMessage = ref('')
const detail = ref(null)
const previewVisible = ref(false)
const editVisible = ref(false)
const editSubmitting = ref(false)
const editFormRef = ref(null)
const reasonVisible = ref(false)
const reasonAction = ref(null)
const statusSubmitting = ref(false)

const editForm = reactive({
  contract_name: '',
  category: 'main_contract',
  remark: '',
})

const editRules = {
  contract_name: [{ required: true, message: '请输入合同名称', trigger: 'blur' }],
  category: [{ required: true, message: '请选择文件类别', trigger: 'change' }],
}

const canEdit = computed(
  () => detail.value && EDITABLE_STATUSES.includes(detail.value.status),
)
const canDelete = computed(
  () => detail.value && DELETABLE_STATUSES.includes(detail.value.status),
)
const statusActions = computed(() => {
  if (!detail.value) return []
  return ARCHIVE_STATUS_ACTIONS[detail.value.status] || []
})
const reasonTitle = computed(() =>
  reasonAction.value ? `${reasonAction.value.label}原因` : '请填写原因',
)

function idTypeLabel(idType) {
  return ID_TYPES[idType]?.label || idType
}

function actionLabel(action) {
  return ARCHIVE_ACTION_LABELS[action] || action
}

function statusLabel(status) {
  if (!status) return '—'
  return ARCHIVE_STATUS[status]?.label || status
}

function goBack() {
  router.push('/archives')
}

async function loadDetail() {
  loading.value = true
  errorMessage.value = ''
  try {
    detail.value = await getArchive(route.params.id)
  } catch (error) {
    detail.value = null
    errorMessage.value = extractErrorMessage(error, '加载档案详情失败')
  } finally {
    loading.value = false
  }
}

async function handleDownload() {
  if (!detail.value) return
  try {
    const response = await downloadArchive(detail.value.id)
    saveBlob(response.data, detail.value.original_filename || 'download')
  } catch {
    // 错误提示已由请求拦截器统一处理
  }
}

function openEditDialog() {
  if (!detail.value) return
  editForm.contract_name = detail.value.contract_name
  editForm.category = detail.value.category
  editForm.remark = detail.value.remark || ''
  editVisible.value = true
}

async function submitEdit() {
  if (!editFormRef.value || !detail.value) return
  try {
    await editFormRef.value.validate()
  } catch {
    return
  }
  editSubmitting.value = true
  try {
    await updateArchive(detail.value.id, {
      contract_name: editForm.contract_name.trim(),
      category: editForm.category,
      remark: editForm.remark === '' ? null : editForm.remark,
    })
    ElMessage.success('档案信息已更新')
    editVisible.value = false
    await loadDetail()
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    editSubmitting.value = false
  }
}

async function executeStatusAction(actionConfig, reason) {
  if (!detail.value) return
  statusSubmitting.value = true
  try {
    const payload = buildStatusPayload(actionConfig, reason)
    detail.value = await changeStatus(detail.value.id, payload)
    ElMessage.success('状态已更新')
    reasonVisible.value = false
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    statusSubmitting.value = false
  }
}

async function handleStatusAction(action) {
  if (action.needReason) {
    reasonAction.value = action
    reasonVisible.value = true
    return
  }
  try {
    await ElMessageBox.confirm(action.confirmText, '提示', {
      type: 'warning',
      confirmButtonText: '确认',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  await executeStatusAction(action, undefined)
}

async function submitReasonStatus(reason) {
  if (!reasonAction.value) return
  await executeStatusAction(reasonAction.value, reason)
}

async function handleDelete() {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm('删除后不可恢复，确认删除该档案？', '提示', {
      type: 'warning',
      confirmButtonText: '确认删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    const result = await deleteArchive(detail.value.id)
    if (result?.storage_cleanup_failed) {
      ElMessage.warning('档案已删除，但对象存储清理失败，请联系管理员')
    } else {
      ElMessage.success('档案已删除')
    }
    await router.push('/archives')
  } catch {
    // 错误提示已由请求拦截器统一处理
  }
}

onMounted(loadDetail)
</script>

<style scoped>
.archive-detail-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.detail-alert {
  margin-bottom: 8px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.header-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  font-weight: 600;
}
.header-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.section-title {
  font-size: 15px;
  font-weight: 600;
}
.sha-text {
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  word-break: break-all;
}
.timeline-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  font-size: 14px;
}
.timeline-status {
  color: var(--text-2);
}
.timeline-operator {
  color: var(--muted);
  font-size: 13px;
}
.timeline-reason {
  margin-top: 4px;
  font-size: 13px;
  color: var(--text-2);
}
.full-width {
  width: 100%;
}
</style>
