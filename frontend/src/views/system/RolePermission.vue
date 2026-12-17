<template>
  <div
    v-loading="loading"
    class="role-page"
  >
    <el-row :gutter="16">
      <el-col
        :xs="24"
        :md="7"
      >
        <el-card shadow="never">
          <template #header>
            <span class="card-title">角色列表</span>
          </template>
          <div
            v-for="role in roles"
            :key="role.id"
            class="role-card"
            :class="{ active: role.id === selectedRoleId }"
            @click="selectRole(role.id)"
          >
            <div class="role-head">
              <span class="role-name">{{ role.name }}</span>
              <el-tag
                v-if="role.code === 'admin'"
                type="warning"
                size="small"
              >
                固定全部权限
              </el-tag>
            </div>
            <div class="role-code">
              {{ role.code }}
            </div>
            <div class="role-desc">
              {{ role.description || '—' }}
            </div>
            <div class="role-count">
              权限点：{{ role.permission_ids.length }} 个
            </div>
          </div>
        </el-card>
      </el-col>

      <el-col
        :xs="24"
        :md="17"
      >
        <el-card shadow="never">
          <template #header>
            <div class="header-row">
              <span class="card-title">
                权限点配置{{ selectedRole ? ` - ${selectedRole.name}` : '' }}
              </span>
              <el-button
                type="primary"
                :disabled="!selectedRole || isAdminRole"
                :loading="saving"
                @click="handleSave"
              >
                保存
              </el-button>
            </div>
          </template>

          <el-alert
            v-if="isAdminRole"
            title="管理员角色固定拥有全部权限，不可修改"
            type="info"
            show-icon
            :closable="false"
            class="admin-alert"
          />
          <el-alert
            v-else
            title="保存后，权限变更将在对应用户的下一次操作时生效"
            type="info"
            show-icon
            :closable="false"
            class="admin-alert"
          />

          <el-checkbox-group
            v-model="selectedPermissionIds"
            :disabled="isAdminRole"
          >
            <div
              v-for="group in permissionGroups"
              :key="group.module"
              class="module-card"
            >
              <div class="module-title">
                {{ group.module }}
              </div>
              <div class="permission-list">
                <el-checkbox
                  v-for="permission in group.items"
                  :key="permission.id"
                  :value="permission.id"
                  class="permission-item"
                >
                  <span class="perm-name">{{ permission.name }}</span>
                  <span class="perm-code">{{ permission.code }}</span>
                  <el-tag
                    size="small"
                    type="info"
                    effect="plain"
                  >
                    {{ permission.type === 'menu' ? '菜单' : '操作' }}
                  </el-tag>
                </el-checkbox>
              </div>
            </div>
          </el-checkbox-group>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { listPermissions } from '@/api/permissions'
import { listRoles, updateRolePermissions } from '@/api/roles'

const loading = ref(false)
const saving = ref(false)
const roles = ref([])
const permissions = ref([])
const selectedRoleId = ref(null)
const selectedPermissionIds = ref([])

const selectedRole = computed(
  () => roles.value.find((role) => role.id === selectedRoleId.value) || null,
)
const isAdminRole = computed(() => selectedRole.value?.code === 'admin')

const permissionGroups = computed(() => {
  const groups = []
  const indexByModule = new Map()
  for (const permission of permissions.value) {
    if (!indexByModule.has(permission.module)) {
      indexByModule.set(permission.module, groups.length)
      groups.push({ module: permission.module, items: [] })
    }
    groups[indexByModule.get(permission.module)].items.push(permission)
  }
  return groups
})

function selectRole(roleId) {
  const role = roles.value.find((item) => item.id === roleId)
  if (!role) return
  selectedRoleId.value = role.id
  selectedPermissionIds.value = [...role.permission_ids]
}

async function loadData(keepSelection = true) {
  loading.value = true
  try {
    const [roleList, permissionList] = await Promise.all([
      listRoles(),
      listPermissions(),
    ])
    roles.value = Array.isArray(roleList) ? roleList : []
    permissions.value = Array.isArray(permissionList) ? permissionList : []
    const targetId =
      keepSelection && roles.value.some((role) => role.id === selectedRoleId.value)
        ? selectedRoleId.value
        : roles.value[0]?.id
    if (targetId !== undefined) {
      selectRole(targetId)
    }
  } catch {
    roles.value = []
    permissions.value = []
  } finally {
    loading.value = false
  }
}

async function handleSave() {
  if (!selectedRole.value || isAdminRole.value) return
  try {
    await ElMessageBox.confirm('确认保存角色权限配置？', '提示', {
      type: 'warning',
      confirmButtonText: '保存',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  saving.value = true
  try {
    await updateRolePermissions(selectedRole.value.id, {
      permission_ids: selectedPermissionIds.value,
    })
    ElMessage.success('保存成功，权限变更将在用户下次操作时生效')
    await loadData(true)
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    saving.value = false
  }
}

onMounted(() => loadData(false))
</script>

<style scoped>
.role-page {
  min-height: 300px;
}
.card-title {
  font-size: 15px;
  font-weight: 600;
}
.role-card {
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 6px;
  margin-bottom: 12px;
  cursor: pointer;
  transition: border-color 0.2s, background-color 0.2s;
}
.role-card:last-child {
  margin-bottom: 0;
}
.role-card:hover {
  border-color: var(--ink);
}
.role-card.active {
  border-color: var(--ink);
  background: #f3ede3;
}
.role-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.role-name {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}
.role-code {
  margin-top: 4px;
  font-size: 12px;
  color: var(--muted);
}
.role-desc {
  margin-top: 6px;
  font-size: 13px;
  color: var(--text-2);
}
.role-count {
  margin-top: 6px;
  font-size: 12px;
  color: var(--ink);
}
.header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.admin-alert {
  margin-bottom: 16px;
}
.module-card {
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 12px 16px;
  margin-bottom: 14px;
}
.module-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
  margin-bottom: 10px;
}
.permission-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.permission-item {
  height: auto;
}
.perm-name {
  margin-right: 8px;
  color: var(--text);
}
.perm-code {
  margin-right: 8px;
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  color: var(--muted);
}
</style>
