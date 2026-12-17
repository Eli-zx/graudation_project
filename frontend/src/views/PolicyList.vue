<template>
  <div class="policy-page">
    <div class="page-hero">
      <div>
        <p class="page-hero__eyebrow">
          POLICY LEDGER
        </p>
        <h2 class="page-hero__title">
          保单台账
        </h2>
        <p class="page-hero__sub">
          以保单为主线汇总投保人、被保险人、险种与合同档案归档进度
        </p>
      </div>
      <div class="page-hero__meta">
        共 {{ total }} 张保单
      </div>
    </div>

    <el-card
      shadow="never"
      class="filter-card"
    >
      <el-form
        :inline="true"
        class="filter-form"
        @submit.prevent="handleSearch"
      >
        <el-form-item label="保单编号">
          <el-input
            v-model="filters.policy_number"
            placeholder="保单编号关键字"
            clearable
            class="policy-number-input"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item label="险种">
          <el-select
            v-model="filters.product_id"
            placeholder="全部险种"
            clearable
            class="product-select"
          >
            <el-option
              v-for="product in products"
              :key="product.id"
              :label="product.name"
              :value="product.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="登记人">
          <el-select
            v-model="filters.created_by"
            placeholder="全部登记人"
            clearable
            class="creator-select"
          >
            <el-option
              v-for="creator in creators"
              :key="creator.user_id"
              :label="creator.real_name"
              :value="creator.user_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item class="filter-actions">
          <el-button
            type="primary"
            native-type="submit"
          >
            查询
          </el-button>
          <el-button
            :disabled="loading"
            @click="handleReset"
          >
            重置
          </el-button>
          <el-button
            v-perm="'archive:create'"
            @click="router.push('/registration')"
          >
            业务登记
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card
      shadow="never"
      class="table-card"
    >
      <div class="table-toolbar">
        <span class="result-count">共 {{ total }} 条保单记录</span>
      </div>
      <el-table
        v-loading="loading"
        :data="rows"
        row-key="id"
        class="policy-table"
      >
        <el-table-column
          label="保单编号"
          min-width="160"
        >
          <template #default="{ row }">
            <button
              type="button"
              class="policy-link"
              @click="goArchives(row)"
            >
              {{ row.policy_number }}
            </button>
          </template>
        </el-table-column>
        <el-table-column
          prop="product_name"
          label="险种"
          width="112"
        />
        <el-table-column
          prop="policyholder_name"
          label="投保人"
          width="86"
        />
        <el-table-column
          prop="insured_name"
          label="被保险人"
          width="86"
        />
        <el-table-column
          label="保险期间"
          width="172"
        >
          <template #default="{ row }">
            <span class="period-text">
              {{ formatDate(row.effective_date) }} 至 {{ formatDate(row.expiry_date) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column
          label="归档进度"
          width="132"
        >
          <template #default="{ row }">
            <div
              v-if="row.archive_count > 0"
              class="progress-cell"
            >
              <div class="progress-text">
                <span>已归档 {{ row.archived_count }} / 共 {{ row.archive_count }}</span>
              </div>
              <div class="progress-track">
                <span
                  class="progress-fill"
                  :style="{ width: progressPercent(row) + '%' }"
                />
              </div>
            </div>
            <span
              v-else
              class="muted-text"
            >暂无档案</span>
          </template>
        </el-table-column>
        <el-table-column
          prop="created_by_name"
          label="登记人"
          width="76"
        >
          <template #default="{ row }">
            {{ row.created_by_name || '—' }}
          </template>
        </el-table-column>
        <el-table-column
          label="登记时间"
          width="150"
        >
          <template #default="{ row }">
            {{ formatDateTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="84"
        >
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              @click="goArchives(row)"
            >
              查看档案
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无符合条件的保单" />
        </template>
      </el-table>

      <div class="table-pagination">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="PAGE_SIZES"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @current-change="fetchList"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listRegistrars } from '@/api/archives'
import { listPolicies } from '@/api/policies'
import { listProducts } from '@/api/products'
import { formatDate, formatDateTime } from '@/utils/formatting'
import { DEFAULT_PAGE_SIZE, PAGE_SIZES } from '@/utils/constants'

const route = useRoute()
const router = useRouter()

const filters = reactive({
  policy_number: '',
  product_id: null,
  created_by: null,
})
const products = ref([])
const creators = ref([])
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(DEFAULT_PAGE_SIZE)
const loading = ref(false)

function buildParams() {
  const params = { page: page.value, page_size: pageSize.value }
  const keyword = filters.policy_number.trim()
  if (keyword) params.policy_number = keyword
  if (filters.product_id !== null && filters.product_id !== undefined) {
    params.product_id = filters.product_id
  }
  if (filters.created_by !== null && filters.created_by !== undefined) {
    params.created_by = filters.created_by
  }
  return params
}

async function fetchList() {
  loading.value = true
  try {
    const data = await listPolicies(buildParams())
    rows.value = data?.items || []
    total.value = data?.total || 0
  } catch {
    // 错误提示已由请求拦截器统一处理，保留当前数据
  } finally {
    loading.value = false
  }
}

async function handleSearch() {
  page.value = 1
  await fetchList()
}

async function handleReset() {
  filters.policy_number = ''
  filters.product_id = null
  filters.created_by = null
  page.value = 1
  await fetchList()
}

async function handleSizeChange() {
  page.value = 1
  await fetchList()
}

function progressPercent(row) {
  if (!row.archive_count) return 0
  return Math.round((row.archived_count / row.archive_count) * 100)
}

function goArchives(row) {
  router.push({
    path: '/archives',
    query: { policy_number: row.policy_number },
  })
}

onMounted(async () => {
  if (typeof route.query.policy_number === 'string') {
    filters.policy_number = route.query.policy_number
  }
  await Promise.all([
    fetchList(),
    listProducts(true)
      .then((data) => {
        products.value = Array.isArray(data) ? data : []
      })
      .catch(() => {}),
    listRegistrars()
      .then((data) => {
        creators.value = Array.isArray(data) ? data : []
      })
      .catch(() => {}),
  ])
})
</script>

<style scoped>
.policy-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.filter-card :deep(.el-card__body) {
  padding: 16px 18px 2px;
}
.filter-form :deep(.el-form-item) {
  margin-bottom: 14px;
  margin-right: 18px;
}
.policy-number-input {
  width: 190px;
}
.product-select,
.creator-select {
  width: 150px;
}
.filter-actions :deep(.el-button + .el-button) {
  margin-left: 10px;
}
.table-card :deep(.el-card__body) {
  padding: 0;
}
.table-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 18px 12px;
  border-bottom: 1px solid var(--line);
}
.result-count {
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--text-2);
}
.policy-table {
  width: 100%;
}
.policy-link {
  border: 0;
  background: none;
  padding: 0;
  font-family: var(--sans);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  cursor: pointer;
  border-bottom: 1px dashed transparent;
}
.policy-link:hover {
  color: var(--brass);
  border-bottom-color: var(--brass);
}
.period-text {
  font-size: 12px;
  color: var(--text-2);
  white-space: nowrap;
}
.progress-cell {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.progress-text {
  font-size: 12px;
  color: var(--text-2);
}
.progress-track {
  height: 4px;
  width: 100%;
  background: var(--paper-deep);
  border-radius: 2px;
  overflow: hidden;
}
.progress-fill {
  display: block;
  height: 100%;
  background: var(--jade);
  border-radius: 2px;
}
.muted-text {
  font-size: 12px;
  color: var(--muted);
}
.table-pagination {
  display: flex;
  justify-content: flex-end;
  padding: 14px 18px 16px;
  border-top: 1px solid var(--line);
}
</style>
