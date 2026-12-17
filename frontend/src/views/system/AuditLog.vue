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
        <el-form-item label="用户名">
          <el-input
            v-model="filters.username"
            placeholder="用户名关键字"
            clearable
            class="username-input"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item label="动作">
          <el-select
            v-model="filters.action"
            placeholder="全部动作"
            clearable
            filterable
            class="action-select"
          >
            <el-option
              v-for="item in AUDIT_ACTION_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="资源类型">
          <el-select
            v-model="filters.resource_type"
            placeholder="全部类型"
            clearable
            class="resource-select"
          >
            <el-option
              v-for="item in AUDIT_RESOURCE_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="结果">
          <el-select
            v-model="filters.result"
            placeholder="全部结果"
            clearable
            class="result-select"
          >
            <el-option
              v-for="item in AUDIT_RESULT_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="时间范围">
          <el-date-picker
            v-model="filters.dateRange"
            type="datetimerange"
            range-separator="至"
            start-placeholder="开始时间"
            end-placeholder="结束时间"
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

    <el-card shadow="never">
      <el-table
        v-loading="loading"
        :data="list"
        stripe
        row-key="id"
      >
        <el-table-column type="expand">
          <template #default="{ row }">
            <pre class="detail-json">{{ formatDetail(row.detail) }}</pre>
          </template>
        </el-table-column>
        <el-table-column
          label="时间"
          width="170"
        >
          <template #default="{ row }">
            {{ formatDateTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column
          prop="username"
          label="用户名"
          min-width="110"
        >
          <template #default="{ row }">
            {{ row.username || '—' }}
          </template>
        </el-table-column>
        <el-table-column
          label="动作"
          min-width="130"
        >
          <template #default="{ row }">
            {{ AUDIT_ACTIONS[row.action] || row.action }}
          </template>
        </el-table-column>
        <el-table-column
          label="资源类型"
          width="100"
        >
          <template #default="{ row }">
            {{ AUDIT_RESOURCE_TYPES[row.resource_type] || row.resource_type }}
          </template>
        </el-table-column>
        <el-table-column
          prop="resource_id"
          label="资源 ID"
          width="110"
        >
          <template #default="{ row }">
            {{ row.resource_id || '—' }}
          </template>
        </el-table-column>
        <el-table-column
          label="结果"
          width="90"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.result === 'success' ? 'success' : 'danger'"
              size="small"
            >
              {{ AUDIT_RESULTS[row.result] || row.result }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          prop="ip_address"
          label="IP"
          min-width="120"
        >
          <template #default="{ row }">
            {{ row.ip_address || '—' }}
          </template>
        </el-table-column>
        <el-table-column
          prop="request_id"
          label="request_id"
          min-width="150"
          show-overflow-tooltip
        />
        <template #empty>
          <el-empty description="暂无审计日志" />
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
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { listAuditLogs } from '@/api/audit'
import {
  AUDIT_ACTIONS,
  AUDIT_ACTION_OPTIONS,
  AUDIT_RESOURCE_OPTIONS,
  AUDIT_RESOURCE_TYPES,
  AUDIT_RESULTS,
  AUDIT_RESULT_OPTIONS,
  PAGE_SIZES,
} from '@/utils/constants'
import { formatDateTime } from '@/utils/formatting'

const filters = reactive({
  username: '',
  action: null,
  resource_type: null,
  result: null,
  dateRange: null,
})
const list = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

function formatDetail(detail) {
  if (detail === null || detail === undefined) return '—'
  return JSON.stringify(detail, null, 2)
}

function buildParams() {
  const params = { page: page.value, page_size: pageSize.value }
  const username = filters.username.trim()
  if (username) params.username = username
  if (filters.action) params.action = filters.action
  if (filters.resource_type) params.resource_type = filters.resource_type
  if (filters.result) params.result = filters.result
  if (Array.isArray(filters.dateRange) && filters.dateRange.length === 2) {
    params.date_from = new Date(filters.dateRange[0]).toISOString()
    params.date_to = new Date(filters.dateRange[1]).toISOString()
  }
  return params
}

async function fetchList() {
  loading.value = true
  try {
    const data = await listAuditLogs(buildParams())
    list.value = data?.items || []
    total.value = data?.total || 0
  } catch {
    list.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function handleSearch() {
  page.value = 1
  await fetchList()
}

async function handleReset() {
  Object.assign(filters, {
    username: '',
    action: null,
    resource_type: null,
    result: null,
    dateRange: null,
  })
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

onMounted(fetchList)
</script>

<style scoped>
.system-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.username-input {
  width: 150px;
}
.action-select {
  width: 170px;
}
.resource-select {
  width: 130px;
}
.result-select {
  width: 110px;
}
.table-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.detail-json {
  margin: 0;
  padding: 8px 12px;
  background: var(--surface-muted);
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
