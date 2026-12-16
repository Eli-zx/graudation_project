<template>
  <div class="system-page">
    <el-card shadow="never">
      <div class="table-toolbar">
        <span class="toolbar-title">险种字典</span>
        <el-button
          type="primary"
          @click="openCreateDialog"
        >
          新增险种
        </el-button>
      </div>

      <el-table
        v-loading="loading"
        :data="list"
        stripe
      >
        <el-table-column
          prop="code"
          label="险种编码"
          min-width="150"
        />
        <el-table-column
          prop="name"
          label="名称"
          min-width="160"
        />
        <el-table-column
          label="状态"
          width="110"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.status === 'active' ? 'success' : 'info'"
              size="small"
            >
              {{ row.status === 'active' ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="更新时间"
          width="180"
        >
          <template #default="{ row }">
            {{ formatDateTime(row.updated_at) }}
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="180"
          fixed="right"
        >
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              @click="openEditDialog(row)"
            >
              编辑
            </el-button>
            <el-button
              link
              :type="row.status === 'active' ? 'danger' : 'success'"
              @click="handleToggleStatus(row)"
            >
              {{ row.status === 'active' ? '停用' : '启用' }}
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无险种数据" />
        </template>
      </el-table>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="dialogMode === 'create' ? '新增险种' : '编辑险种'"
      width="440px"
    >
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="90px"
      >
        <el-form-item
          label="险种编码"
          prop="code"
        >
          <el-input
            v-model="form.code"
            placeholder="2~50 位字母、数字或下划线"
            maxlength="50"
          />
        </el-form-item>
        <el-form-item
          label="险种名称"
          prop="name"
        >
          <el-input
            v-model="form.name"
            placeholder="1~100 个字符"
            maxlength="100"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitForm"
        >
          保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createProduct,
  listProducts,
  updateProduct,
  updateProductStatus,
} from '@/api/products'
import { formatDateTime } from '@/utils/formatting'

const PRODUCT_CODE_PATTERN = /^[A-Za-z0-9_]{2,50}$/

const list = ref([])
const loading = ref(false)
const submitting = ref(false)
const dialogVisible = ref(false)
const dialogMode = ref('create')
const editingId = ref(null)
const formRef = ref(null)
const form = reactive({ code: '', name: '' })

const rules = {
  code: [
    { required: true, message: '请输入险种编码', trigger: 'blur' },
    {
      pattern: PRODUCT_CODE_PATTERN,
      message: '险种编码须为 2~50 位字母、数字或下划线',
      trigger: 'blur',
    },
  ],
  name: [{ required: true, message: '请输入险种名称', trigger: 'blur' }],
}

async function fetchList() {
  loading.value = true
  try {
    const data = await listProducts(true)
    list.value = Array.isArray(data) ? data : []
  } catch {
    list.value = []
  } finally {
    loading.value = false
  }
}

function openCreateDialog() {
  dialogMode.value = 'create'
  editingId.value = null
  form.code = ''
  form.name = ''
  dialogVisible.value = true
}

function openEditDialog(row) {
  dialogMode.value = 'edit'
  editingId.value = row.id
  form.code = row.code
  form.name = row.name
  dialogVisible.value = true
}

async function submitForm() {
  if (!formRef.value) return
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  submitting.value = true
  try {
    const payload = { code: form.code.trim(), name: form.name.trim() }
    if (dialogMode.value === 'create') {
      await createProduct(payload)
      ElMessage.success('险种已创建')
    } else {
      await updateProduct(editingId.value, payload)
      ElMessage.success('险种已更新')
    }
    dialogVisible.value = false
    await fetchList()
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    submitting.value = false
  }
}

async function handleToggleStatus(row) {
  const nextStatus = row.status === 'active' ? 'disabled' : 'active'
  const actionText = nextStatus === 'disabled' ? '停用' : '启用'
  try {
    await ElMessageBox.confirm(
      `确认${actionText}险种「${row.name}」？`,
      '提示',
      { type: 'warning', confirmButtonText: actionText, cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await updateProductStatus(row.id, nextStatus)
    ElMessage.success(`险种已${actionText}`)
    await fetchList()
  } catch {
    // 错误提示已由请求拦截器统一处理
  }
}

onMounted(fetchList)
</script>

<style scoped>
.system-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.table-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.toolbar-title {
  font-size: 15px;
  font-weight: 600;
}
</style>
