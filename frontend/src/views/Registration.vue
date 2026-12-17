<template>
  <div class="registration-page">
    <el-card
      shadow="never"
      class="steps-card"
    >
      <el-steps
        :active="step"
        finish-status="success"
        align-center
      >
        <el-step title="客户与保单信息" />
        <el-step title="上传合同文件" />
        <el-step title="完成" />
      </el-steps>
    </el-card>

    <!-- 第 1 步：客户与保单信息 -->
    <el-card
      v-if="step === 0"
      shadow="never"
    >
      <el-radio-group
        v-model="mode"
        class="mode-switch"
        @change="handleModeChange"
      >
        <el-radio value="new">
          新建保单登记
        </el-radio>
        <el-radio value="existing">
          已有保单补充上传
        </el-radio>
      </el-radio-group>

      <template v-if="mode === 'existing'">
        <el-alert
          v-if="lookupError"
          :title="lookupError"
          type="warning"
          show-icon
          :closable="false"
          class="step-alert"
        />
        <div class="lookup-row">
          <el-input
            v-model="lookupNumber"
            placeholder="请输入已有保单编号"
            clearable
            class="lookup-input"
            @keyup.enter="handleLookup"
          />
          <el-button
            type="primary"
            :loading="lookupLoading"
            @click="handleLookup"
          >
            查询保单
          </el-button>
        </div>
        <div
          v-if="lookupPolicyData"
          class="lookup-result"
        >
          <el-descriptions
            :column="2"
            border
            size="small"
          >
            <el-descriptions-item label="保单编号">
              {{ lookupPolicyData.policy_number }}
            </el-descriptions-item>
            <el-descriptions-item label="险种">
              {{ lookupPolicyData.product.name }}
            </el-descriptions-item>
            <el-descriptions-item label="投保人">
              {{ lookupPolicyData.policyholder.name }}（{{
                lookupPolicyData.policyholder.id_number_masked
              }}）
            </el-descriptions-item>
            <el-descriptions-item label="被保险人">
              {{ lookupPolicyData.insured.name }}（{{ lookupPolicyData.insured.id_number_masked }}）
            </el-descriptions-item>
            <el-descriptions-item label="合同生效日">
              {{ lookupPolicyData.effective_date }}
            </el-descriptions-item>
            <el-descriptions-item label="合同终止日">
              {{ lookupPolicyData.expiry_date }}
            </el-descriptions-item>
          </el-descriptions>
          <div class="step-actions">
            <el-button
              type="primary"
              @click="goUploadExisting"
            >
              下一步
            </el-button>
          </div>
        </div>
      </template>

      <template v-else>
        <el-alert
          v-if="submitError"
          :title="submitError"
          type="error"
          show-icon
          :closable="false"
          class="step-alert"
        />
        <el-form
          ref="policyFormRef"
          :model="policyForm"
          :rules="policyRules"
          label-width="110px"
          class="policy-form"
        >
          <el-form-item
            label="保单编号"
            prop="policy_number"
          >
            <el-input
              v-model="policyForm.policy_number"
              placeholder="4~50 位字母、数字、下划线或连字符"
              maxlength="50"
            />
          </el-form-item>
          <el-form-item
            label="险种"
            prop="product_id"
          >
            <el-select
              v-model="policyForm.product_id"
              placeholder="请选择险种"
              class="full-width"
            >
              <el-option
                v-for="product in products"
                :key="product.id"
                :label="product.name"
                :value="product.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item
            label="合同生效日"
            prop="effective_date"
          >
            <el-date-picker
              v-model="policyForm.effective_date"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="请选择生效日期"
              class="full-width"
            />
          </el-form-item>
          <el-form-item
            label="合同终止日"
            prop="expiry_date"
          >
            <el-date-picker
              v-model="policyForm.expiry_date"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="请选择终止日期"
              class="full-width"
            />
          </el-form-item>
          <el-form-item label="备注">
            <el-input
              v-model="policyForm.remark"
              type="textarea"
              :rows="2"
              maxlength="500"
              show-word-limit
              placeholder="选填"
            />
          </el-form-item>
        </el-form>

        <el-card
          shadow="never"
          class="customer-card"
        >
          <CustomerFormFields
            v-model="holder"
            label="投保人信息"
          />
        </el-card>
        <el-card
          shadow="never"
          class="customer-card"
        >
          <CustomerFormFields
            v-model="insured"
            label="被保险人信息"
          />
        </el-card>

        <div class="step-actions">
          <el-button
            type="primary"
            :loading="submittingPolicy"
            @click="submitPolicy"
          >
            下一步
          </el-button>
        </div>
      </template>
    </el-card>

    <!-- 第 2 步：上传合同文件 -->
    <el-card
      v-if="step === 1"
      shadow="never"
    >
      <el-card
        shadow="never"
        class="summary-card"
      >
        <el-descriptions
          :column="2"
          border
          size="small"
        >
          <el-descriptions-item label="保单编号">
            {{ policySummary?.policy_number }}
          </el-descriptions-item>
          <el-descriptions-item label="险种">
            {{ policySummary?.product?.name }}
          </el-descriptions-item>
          <el-descriptions-item label="投保人">
            {{ policySummary?.policyholder?.name }}
          </el-descriptions-item>
          <el-descriptions-item label="被保险人">
            {{ policySummary?.insured?.name }}
          </el-descriptions-item>
        </el-descriptions>
      </el-card>

      <el-alert
        v-if="uploadError"
        :title="uploadError"
        type="error"
        show-icon
        :closable="false"
        class="step-alert"
      />
      <el-alert
        v-for="(error, index) in fileErrors"
        :key="index"
        :title="error"
        type="warning"
        show-icon
        :closable="false"
        class="step-alert"
      />

      <el-upload
        drag
        multiple
        action="#"
        :auto-upload="false"
        :show-file-list="false"
        accept=".pdf,.ofd,.jpg,.jpeg,.png"
        :on-change="handleFileChange"
      >
        <el-icon class="el-icon--upload">
          <UploadFilled />
        </el-icon>
        <div class="el-upload__text">
          将合同文件拖到此处，或
          <em>点击选择文件</em>
        </div>
        <template #tip>
          <div class="el-upload__tip">
            支持 PDF / OFD / JPG / PNG，单文件不超过 20MB，单次最多 10 个文件
          </div>
        </template>
      </el-upload>

      <el-table
        v-if="fileRows.length > 0"
        :data="fileRows"
        border
        class="file-table"
      >
        <el-table-column
          label="文件"
          min-width="190"
        >
          <template #default="{ row }">
            <div class="file-name">
              {{ row.filename }}
            </div>
            <div class="file-meta">
              {{ row.ext.toUpperCase() }} · {{ formatFileSize(row.size) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column
          label="合同名称"
          min-width="200"
        >
          <template #default="{ row }">
            <el-input
              v-model="row.contract_name"
              maxlength="200"
              placeholder="请输入合同名称"
            />
          </template>
        </el-table-column>
        <el-table-column
          label="文件类别"
          width="150"
        >
          <template #default="{ row }">
            <el-select v-model="row.category">
              <el-option
                v-for="item in FILE_CATEGORY_OPTIONS"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column
          label="备注"
          min-width="160"
        >
          <template #default="{ row }">
            <el-input
              v-model="row.remark"
              maxlength="500"
              placeholder="选填"
            />
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="90"
        >
          <template #default="{ $index }">
            <el-button
              link
              type="danger"
              @click="removeFileRow($index)"
            >
              移除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="step-actions">
        <el-button @click="resetAll">
          返回登记首页
        </el-button>
        <el-button
          type="primary"
          :loading="uploading"
          @click="submitUpload"
        >
          提交上传
        </el-button>
      </div>
    </el-card>

    <!-- 第 3 步：完成 -->
    <el-card
      v-if="step === 2"
      shadow="never"
    >
      <el-result
        icon="success"
        title="登记完成"
        sub-title="合同文件已上传并生成待归档档案"
      />
      <el-table
        :data="createdArchives"
        border
      >
        <el-table-column
          prop="contract_name"
          label="合同名称"
          min-width="160"
        />
        <el-table-column
          label="文件类别"
          width="120"
        >
          <template #default="{ row }">
            <CategoryTag :category="row.category" />
          </template>
        </el-table-column>
        <el-table-column
          label="状态"
          width="120"
        >
          <template #default="{ row }">
            <ArchiveStatusTag :status="row.status" />
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="120"
        >
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              @click="goArchiveDetail(row)"
            >
              查看详情
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="step-actions">
        <el-button @click="goArchiveList">
          查看档案列表
        </el-button>
        <el-button
          type="primary"
          @click="resetAll"
        >
          再登记一份保单
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { UploadFilled } from '@element-plus/icons-vue'
import { listProducts } from '@/api/products'
import { lookupPolicy, registerPolicy, uploadArchives } from '@/api/policies'
import ArchiveStatusTag from '@/components/ArchiveStatusTag.vue'
import CategoryTag from '@/components/CategoryTag.vue'
import CustomerFormFields from '@/components/CustomerFormFields.vue'
import { FILE_CATEGORY_OPTIONS } from '@/utils/constants'
import { extractErrorMessage, formatFileSize } from '@/utils/formatting'
import {
  MAX_UPLOAD_FILES,
  buildUploadMetadata,
  defaultContractName,
  getFileExtension,
  validateFiles,
} from '@/utils/uploadValidation'

const router = useRouter()

const step = ref(0)
const mode = ref('new')
const products = ref([])
const policyFormRef = ref(null)
const submittingPolicy = ref(false)
const submitError = ref('')
const lookupNumber = ref('')
const lookupLoading = ref(false)
const lookupError = ref('')
const lookupPolicyData = ref(null)
const holder = ref({})
const insured = ref({})
const policyId = ref(null)
const policySummary = ref(null)
const fileRows = ref([])
const fileErrors = ref([])
const uploadError = ref('')
const uploading = ref(false)
const createdArchives = ref([])
let rowUid = 0

const policyForm = reactive({
  policy_number: '',
  product_id: null,
  effective_date: '',
  expiry_date: '',
  remark: '',
})

const POLICY_NUMBER_PATTERN = /^[A-Za-z0-9_-]{4,50}$/

function validateExpiry(_rule, value, callback) {
  if (!value) {
    callback(new Error('请选择合同终止日'))
    return
  }
  if (policyForm.effective_date && value < policyForm.effective_date) {
    callback(new Error('终止日期不能早于生效日期'))
    return
  }
  callback()
}

const policyRules = {
  policy_number: [
    { required: true, message: '请输入保单编号', trigger: 'blur' },
    {
      pattern: POLICY_NUMBER_PATTERN,
      message: '保单编号须为 4~50 位字母、数字、下划线或连字符',
      trigger: 'blur',
    },
  ],
  product_id: [{ required: true, message: '请选择险种', trigger: 'change' }],
  effective_date: [{ required: true, message: '请选择合同生效日', trigger: 'change' }],
  expiry_date: [{ validator: validateExpiry, trigger: 'change' }],
}

function handleModeChange() {
  submitError.value = ''
  lookupError.value = ''
}

async function handleLookup() {
  const number = lookupNumber.value.trim()
  if (!number) {
    lookupError.value = '请输入保单编号'
    return
  }
  lookupLoading.value = true
  lookupError.value = ''
  lookupPolicyData.value = null
  try {
    lookupPolicyData.value = await lookupPolicy(number)
  } catch (error) {
    lookupError.value =
      error?.code === 'NOT_FOUND' ? '未找到该保单' : extractErrorMessage(error, '查询保单失败')
  } finally {
    lookupLoading.value = false
  }
}

function goUploadExisting() {
  if (!lookupPolicyData.value) return
  policyId.value = lookupPolicyData.value.id
  policySummary.value = lookupPolicyData.value
  uploadError.value = ''
  step.value = 1
}

function buildCustomerRef(customer, label) {
  if (!customer || typeof customer !== 'object') {
    return { error: `请完善${label}信息` }
  }
  if (customer.customer_id) {
    return { value: { customer_id: customer.customer_id } }
  }
  const name = (customer.name || '').trim()
  const idNumber = (customer.id_number || '').trim()
  if (!name || !idNumber) {
    return { error: `请完善${label}信息` }
  }
  const phone = (customer.phone || '').trim()
  return {
    value: {
      name,
      id_type: customer.id_type || 'id_card',
      id_number: idNumber,
      phone: phone || null,
    },
  }
}

async function submitPolicy() {
  if (!policyFormRef.value) return
  submitError.value = ''
  try {
    await policyFormRef.value.validate()
  } catch {
    return
  }
  const holderRef = buildCustomerRef(holder.value, '投保人')
  if (holderRef.error) {
    submitError.value = holderRef.error
    return
  }
  const insuredRef = buildCustomerRef(insured.value, '被保险人')
  if (insuredRef.error) {
    submitError.value = insuredRef.error
    return
  }
  submittingPolicy.value = true
  try {
    const remark = policyForm.remark.trim()
    const policy = await registerPolicy({
      policy_number: policyForm.policy_number.trim(),
      product_id: policyForm.product_id,
      effective_date: policyForm.effective_date,
      expiry_date: policyForm.expiry_date,
      remark: remark || null,
      policyholder: holderRef.value,
      insured: insuredRef.value,
    })
    policyId.value = policy.id
    policySummary.value = policy
    uploadError.value = ''
    fileErrors.value = []
    step.value = 1
  } catch (error) {
    if (error?.code === 'POLICY_NUMBER_EXISTS') {
      submitError.value =
        '保单编号已存在，如为该保单补充文件请切换到“已有保单补充上传”'
    } else {
      submitError.value =
        error?.errors?.[0]?.message || extractErrorMessage(error, '保单登记失败')
    }
  } finally {
    submittingPolicy.value = false
  }
}

function handleFileChange(uploadFile) {
  const raw = uploadFile?.raw
  if (!raw) return
  const { validFiles, errors } = validateFiles([raw], {
    existingCount: fileRows.value.length,
  })
  if (errors.length > 0) {
    fileErrors.value = errors
    ElMessage.warning(errors[0])
    return
  }
  if (validFiles.length === 0) return
  fileErrors.value = []
  const filename = raw.name
  fileRows.value.push({
    uid: ++rowUid,
    raw,
    filename,
    size: raw.size,
    ext: getFileExtension(filename),
    contract_name: defaultContractName(filename),
    category: 'main_contract',
    remark: '',
  })
  if (fileRows.value.length > MAX_UPLOAD_FILES) {
    fileRows.value.pop()
  }
}

function removeFileRow(index) {
  fileRows.value.splice(index, 1)
}

async function submitUpload() {
  uploadError.value = ''
  if (fileRows.value.length === 0) {
    uploadError.value = '请至少上传 1 个合同文件'
    return
  }
  if (fileRows.value.some((row) => !(row.contract_name || '').trim())) {
    uploadError.value = '请填写每个文件的合同名称'
    return
  }
  const formData = new FormData()
  formData.append('metadata', JSON.stringify(buildUploadMetadata(fileRows.value)))
  for (const row of fileRows.value) {
    formData.append('files', row.raw, row.filename)
  }
  uploading.value = true
  try {
    const created = await uploadArchives(policyId.value, formData)
    createdArchives.value = Array.isArray(created) ? created : []
    step.value = 2
  } catch (error) {
    uploadError.value =
      error?.errors?.[0]?.message || extractErrorMessage(error, '上传失败，请稍后重试')
  } finally {
    uploading.value = false
  }
}

function goArchiveDetail(row) {
  router.push(`/archives/${row.id}`)
}

function goArchiveList() {
  router.push('/archives')
}

function resetAll() {
  step.value = 0
  mode.value = 'new'
  lookupNumber.value = ''
  lookupError.value = ''
  lookupPolicyData.value = null
  submitError.value = ''
  Object.assign(policyForm, {
    policy_number: '',
    product_id: null,
    effective_date: '',
    expiry_date: '',
    remark: '',
  })
  holder.value = {}
  insured.value = {}
  policyId.value = null
  policySummary.value = null
  fileRows.value = []
  fileErrors.value = []
  uploadError.value = ''
  createdArchives.value = []
}

onMounted(async () => {
  try {
    const data = await listProducts()
    products.value = Array.isArray(data) ? data : []
  } catch {
    products.value = []
  }
})
</script>

<style scoped>
.registration-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.steps-card :deep(.el-card__body) {
  padding: 20px 24px 8px;
}
.mode-switch {
  margin-bottom: 16px;
}
.step-alert {
  margin-bottom: 12px;
}
.policy-form {
  max-width: 640px;
  margin-top: 8px;
}
.full-width {
  width: 100%;
}
.customer-card {
  margin-top: 12px;
  background: var(--surface-muted);
}
.step-actions {
  margin-top: 20px;
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}
.lookup-row {
  display: flex;
  gap: 12px;
  max-width: 520px;
}
.lookup-input {
  flex: 1;
}
.lookup-result {
  margin-top: 16px;
}
.summary-card {
  margin-bottom: 16px;
  background: var(--surface-muted);
}
.file-table {
  margin-top: 16px;
}
.file-name {
  font-size: 14px;
  color: var(--text);
  word-break: break-all;
}
.file-meta {
  margin-top: 2px;
  font-size: 12px;
  color: var(--muted);
}
</style>
