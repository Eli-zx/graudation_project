<template>
  <div class="system-page">
    <el-card
      shadow="never"
      class="filter-card"
    >
      <el-form
        :inline="true"
        @submit.prevent="handleSearch"
      >
        <el-form-item label="状态">
          <el-select
            v-model="filters.status"
            placeholder="全部状态"
            clearable
            class="status-select"
          >
            <el-option
              v-for="item in USER_STATUS_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="关键字">
          <el-input
            v-model="filters.keyword"
            placeholder="用户名 / 姓名"
            clearable
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            native-type="submit"
          >
            查询
          </el-button>
          <el-button @click="handleReset">
            重置
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card
      shadow="never"
      class="table-card"
    >
      <div class="table-toolbar">
        <span class="toolbar-title">用户列表</span>
        <el-button
          type="primary"
          @click="openCreateDialog"
        >
          新建用户
        </el-button>
      </div>

      <el-table
        v-loading="loading"
        :data="list"
        stripe
      >
        <el-table-column
          prop="username"
          label="用户名"
          min-width="120"
        />
        <el-table-column
          prop="real_name"
          label="姓名"
          min-width="110"
        />
        <el-table-column
          prop="phone"
          label="手机号"
          min-width="130"
        >
          <template #default="{ row }">
            {{ row.phone || '—' }}
          </template>
        </el-table-column>
        <el-table-column
          label="角色"
          min-width="180"
        >
          <template #default="{ row }">
            <el-tag
              v-for="role in row.roles"
              :key="role.id"
              size="small"
              class="role-tag"
            >
              {{ role.name }}
            </el-tag>
            <span v-if="row.roles.length === 0">—</span>
          </template>
        </el-table-column>
        <el-table-column
          label="状态"
          width="100"
        >
          <template #default="{ row }">
            <el-tag
              :type="USER_STATUS[row.status]?.tagType || 'info'"
              size="small"
            >
              {{ USER_STATUS[row.status]?.label || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="创建时间"
          width="170"
        >
          <template #default="{ row }">
            {{ formatDateTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="210"
          fixed="right"
        >
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'pending'"
              link
              type="primary"
              @click="openApproveDialog(row)"
            >
              审核
            </el-button>
            <el-button
              link
              type="primary"
              @click="openEditDialog(row)"
            >
              编辑
            </el-button>
            <el-button
              link
              type="primary"
              @click="openResetDialog(row)"
            >
              重置密码
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无用户数据" />
        </template>
      </el-table>

      <div class="table-pagination">
        <el-pagination
          :current-page="page"
          :page-size="pageSize"
          :page-sizes="PAGE_SIZES"
          :total="total"
          layout="total, sizes, prev, pager, next, jumper"
          @current-change="handlePageChange"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>

    <!-- 新建用户 -->
    <el-dialog
      v-model="createVisible"
      title="新建用户"
      width="480px"
    >
      <el-form
        ref="createFormRef"
        :model="createForm"
        :rules="createRules"
        label-width="90px"
      >
        <el-form-item
          label="用户名"
          prop="username"
        >
          <el-input
            v-model="createForm.username"
            placeholder="3~50 位字母、数字或下划线"
          />
        </el-form-item>
        <el-form-item
          label="初始密码"
          prop="password"
        >
          <el-input
            v-model="createForm.password"
            type="password"
            placeholder="8~64 位，至少包含字母和数字"
            show-password
          />
        </el-form-item>
        <el-form-item
          label="姓名"
          prop="real_name"
        >
          <el-input v-model="createForm.real_name" />
        </el-form-item>
        <el-form-item label="手机号">
          <el-input
            v-model="createForm.phone"
            placeholder="选填"
          />
        </el-form-item>
        <el-form-item
          label="角色"
          prop="role_ids"
        >
          <el-select
            v-model="createForm.role_ids"
            multiple
            placeholder="请选择角色"
            class="full-width"
          >
            <el-option
              v-for="role in roles"
              :key="role.id"
              :label="role.name"
              :value="role.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitCreate"
        >
          创建
        </el-button>
      </template>
    </el-dialog>

    <!-- 审核用户 -->
    <el-dialog
      v-model="approveVisible"
      title="审核用户"
      width="440px"
    >
      <el-descriptions
        :column="1"
        border
        size="small"
        class="dialog-desc"
      >
        <el-descriptions-item label="用户名">
          {{ approveTarget?.username }}
        </el-descriptions-item>
        <el-descriptions-item label="姓名">
          {{ approveTarget?.real_name }}
        </el-descriptions-item>
        <el-descriptions-item label="手机号">
          {{ approveTarget?.phone || '—' }}
        </el-descriptions-item>
      </el-descriptions>
      <el-form
        ref="approveFormRef"
        :model="approveForm"
        :rules="approveRules"
        label-width="70px"
      >
        <el-form-item
          label="角色"
          prop="role_ids"
        >
          <el-select
            v-model="approveForm.role_ids"
            multiple
            placeholder="请分配角色"
            class="full-width"
          >
            <el-option
              v-for="role in roles"
              :key="role.id"
              :label="role.name"
              :value="role.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="approveVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitApprove"
        >
          审核通过
        </el-button>
      </template>
    </el-dialog>

    <!-- 编辑用户 -->
    <el-dialog
      v-model="editVisible"
      title="编辑用户"
      width="480px"
    >
      <el-form
        ref="editFormRef"
        :model="editForm"
        :rules="editRules"
        label-width="90px"
      >
        <el-form-item label="用户名">
          <el-input
            :model-value="editTarget?.username"
            disabled
          />
        </el-form-item>
        <el-form-item
          label="姓名"
          prop="real_name"
        >
          <el-input v-model="editForm.real_name" />
        </el-form-item>
        <el-form-item label="手机号">
          <el-input
            v-model="editForm.phone"
            placeholder="选填"
          />
        </el-form-item>
        <el-form-item
          label="角色"
          prop="role_ids"
        >
          <el-select
            v-model="editForm.role_ids"
            multiple
            placeholder="请选择角色"
            class="full-width"
          >
            <el-option
              v-for="role in roles"
              :key="role.id"
              :label="role.name"
              :value="role.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item
          label="状态"
          prop="status"
        >
          <el-select
            v-model="editForm.status"
            class="full-width"
          >
            <el-option
              label="启用"
              value="active"
            />
            <el-option
              label="停用"
              value="disabled"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitEdit"
        >
          保存
        </el-button>
      </template>
    </el-dialog>

    <!-- 重置密码 -->
    <el-dialog
      v-model="resetVisible"
      title="重置密码"
      width="440px"
    >
      <p class="dialog-tip">
        将为用户 {{ resetTarget?.username }} 重置密码，下次登录需修改密码。
      </p>
      <el-form
        ref="resetFormRef"
        :model="resetForm"
        :rules="resetRules"
        label-width="90px"
      >
        <el-form-item
          label="新密码"
          prop="new_password"
        >
          <el-input
            v-model="resetForm.new_password"
            type="password"
            placeholder="8~64 位，至少包含字母和数字"
            show-password
          />
        </el-form-item>
        <el-form-item
          label="确认密码"
          prop="confirm_password"
        >
          <el-input
            v-model="resetForm.confirm_password"
            type="password"
            show-password
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resetVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitReset"
        >
          确认重置
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  approveUser,
  createUser,
  listUsers,
  resetPassword,
  updateUser,
} from '@/api/users'
import { listRoles } from '@/api/roles'
import {
  PAGE_SIZES,
  USER_STATUS,
  USER_STATUS_OPTIONS,
} from '@/utils/constants'
import { formatDateTime } from '@/utils/formatting'

const PASSWORD_PATTERN = /^(?=.*[A-Za-z])(?=.*[0-9]).{8,64}$/
const USERNAME_PATTERN = /^[A-Za-z0-9_]{3,50}$/

const filters = reactive({ status: null, keyword: '' })
const list = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const submitting = ref(false)
const roles = ref([])

const createVisible = ref(false)
const createFormRef = ref(null)
const createForm = reactive({
  username: '',
  password: '',
  real_name: '',
  phone: '',
  role_ids: [],
})

const approveVisible = ref(false)
const approveFormRef = ref(null)
const approveTarget = ref(null)
const approveForm = reactive({ role_ids: [] })

const editVisible = ref(false)
const editFormRef = ref(null)
const editTarget = ref(null)
const editForm = reactive({
  real_name: '',
  phone: '',
  role_ids: [],
  status: 'active',
})

const resetVisible = ref(false)
const resetFormRef = ref(null)
const resetTarget = ref(null)
const resetForm = reactive({ new_password: '', confirm_password: '' })

const createRules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: USERNAME_PATTERN,
      message: '用户名须为 3~50 位字母、数字或下划线',
      trigger: 'blur',
    },
  ],
  password: [
    { required: true, message: '请输入初始密码', trigger: 'blur' },
    {
      pattern: PASSWORD_PATTERN,
      message: '密码须为 8~64 位且同时包含字母和数字',
      trigger: 'blur',
    },
  ],
  real_name: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  role_ids: [
    { type: 'array', required: true, message: '至少选择一个角色', trigger: 'change' },
  ],
}

const approveRules = {
  role_ids: [
    { type: 'array', required: true, message: '至少分配一个角色', trigger: 'change' },
  ],
}

const editRules = {
  real_name: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  role_ids: [{ type: 'array', required: true, message: '至少选择一个角色', trigger: 'change' }],
  status: [{ required: true, message: '请选择状态', trigger: 'change' }],
}

function validateConfirm(_rule, value, callback) {
  if (!value) {
    callback(new Error('请再次输入新密码'))
    return
  }
  if (value !== resetForm.new_password) {
    callback(new Error('两次输入的密码不一致'))
    return
  }
  callback()
}

const resetRules = {
  new_password: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    {
      pattern: PASSWORD_PATTERN,
      message: '密码须为 8~64 位且同时包含字母和数字',
      trigger: 'blur',
    },
  ],
  confirm_password: [{ validator: validateConfirm, trigger: 'blur' }],
}

async function fetchList() {
  loading.value = true
  try {
    const params = { page: page.value, page_size: pageSize.value }
    if (filters.status) params.status = filters.status
    const keyword = filters.keyword.trim()
    if (keyword) params.keyword = keyword
    const data = await listUsers(params)
    list.value = data?.items || []
    total.value = data?.total || 0
  } catch {
    list.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function loadRoles() {
  try {
    const data = await listRoles()
    roles.value = Array.isArray(data) ? data : []
  } catch {
    roles.value = []
  }
}

async function handleSearch() {
  page.value = 1
  await fetchList()
}

async function handleReset() {
  filters.status = null
  filters.keyword = ''
  page.value = 1
  await fetchList()
}

async function handlePageChange(nextPage) {
  page.value = nextPage
  await fetchList()
}

async function handleSizeChange(nextSize) {
  pageSize.value = nextSize
  page.value = 1
  await fetchList()
}

function openCreateDialog() {
  Object.assign(createForm, {
    username: '',
    password: '',
    real_name: '',
    phone: '',
    role_ids: [],
  })
  createVisible.value = true
}

async function submitCreate() {
  if (!createFormRef.value) return
  try {
    await createFormRef.value.validate()
  } catch {
    return
  }
  submitting.value = true
  try {
    const phone = createForm.phone.trim()
    await createUser({
      username: createForm.username.trim(),
      password: createForm.password,
      real_name: createForm.real_name.trim(),
      phone: phone || null,
      role_ids: createForm.role_ids,
    })
    ElMessage.success('用户已创建，首次登录需修改密码')
    createVisible.value = false
    await fetchList()
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    submitting.value = false
  }
}

function openApproveDialog(row) {
  approveTarget.value = row
  approveForm.role_ids = []
  approveVisible.value = true
}

async function submitApprove() {
  if (!approveFormRef.value || !approveTarget.value) return
  try {
    await approveFormRef.value.validate()
  } catch {
    return
  }
  submitting.value = true
  try {
    await approveUser(approveTarget.value.id, { role_ids: approveForm.role_ids })
    ElMessage.success('审核通过，用户已启用')
    approveVisible.value = false
    await fetchList()
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    submitting.value = false
  }
}

function openEditDialog(row) {
  editTarget.value = row
  Object.assign(editForm, {
    real_name: row.real_name,
    phone: row.phone || '',
    role_ids: row.roles.map((role) => role.id),
    status: row.status === 'pending' ? 'active' : row.status,
  })
  editVisible.value = true
}

async function submitEdit() {
  if (!editFormRef.value || !editTarget.value) return
  try {
    await editFormRef.value.validate()
  } catch {
    return
  }
  submitting.value = true
  try {
    const phone = editForm.phone.trim()
    await updateUser(editTarget.value.id, {
      real_name: editForm.real_name.trim(),
      phone: phone || null,
      role_ids: editForm.role_ids,
      status: editForm.status,
    })
    ElMessage.success('用户信息已更新')
    editVisible.value = false
    await fetchList()
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    submitting.value = false
  }
}

function openResetDialog(row) {
  resetTarget.value = row
  resetForm.new_password = ''
  resetForm.confirm_password = ''
  resetVisible.value = true
}

async function submitReset() {
  if (!resetFormRef.value || !resetTarget.value) return
  try {
    await resetFormRef.value.validate()
  } catch {
    return
  }
  submitting.value = true
  try {
    await resetPassword(resetTarget.value.id, {
      new_password: resetForm.new_password,
    })
    ElMessage.success('重置成功，用户下次登录需修改密码')
    resetVisible.value = false
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadRoles(), fetchList()])
})
</script>

<style scoped>
.system-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.status-select {
  width: 140px;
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
.role-tag {
  margin-right: 4px;
}
.table-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.full-width {
  width: 100%;
}
.dialog-desc {
  margin-bottom: 16px;
}
.dialog-tip {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--text-2);
}
</style>
