<template>
  <div class="archive-list-page">
    <el-card
      class="filter-card"
      shadow="never"
    >
      <el-form
        :inline="true"
        class="filter-form"
        @submit.prevent="handleSearch"
      >
        <el-form-item label="保单编号">
          <el-input
            v-model="filters.policy_number"
            placeholder="请输入保单编号"
            clearable
            class="policy-number-input"
          />
        </el-form-item>
        <el-form-item>
          <el-select
            v-model="filters.policy_number_mode"
            class="mode-select"
          >
            <el-option
              label="精确"
              value="exact"
            />
            <el-option
              label="模糊"
              value="fuzzy"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="合同名称">
          <el-input
            v-model="filters.contract_name"
            placeholder="合同名称关键字"
            clearable
          />
        </el-form-item>
        <el-form-item label="归档状态">
          <el-select
            v-model="filters.status"
            multiple
            collapse-tags
            placeholder="全部状态"
            clearable
            class="status-select"
          >
            <el-option
              v-for="item in ARCHIVE_STATUS_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>

        <template v-if="showAdvanced">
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
          <el-form-item label="投保人">
            <el-input
              v-model="filters.policyholder_name"
              placeholder="投保人姓名"
              clearable
            />
          </el-form-item>
          <el-form-item label="被保险人">
            <el-input
              v-model="filters.insured_name"
              placeholder="被保险人姓名"
              clearable
            />
          </el-form-item>
          <el-form-item label="证件号">
            <el-input
              v-model="filters.id_number"
              placeholder="完整证件号，精确查询"
              clearable
            />
          </el-form-item>
          <el-form-item label="登记人">
            <el-select
              v-model="filters.registered_by"
              placeholder="全部登记人"
              clearable
              class="registrar-select"
            >
              <el-option
                v-for="registrar in registrars"
                :key="registrar.user_id"
                :label="registrar.real_name"
                :value="registrar.user_id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="登记时间">
            <el-date-picker
              v-model="filters.registeredRange"
              type="datetimerange"
              range-separator="至"
              start-placeholder="登记开始时间"
              end-placeholder="登记结束时间"
            />
          </el-form-item>
          <el-form-item label="归档时间">
            <el-date-picker
              v-model="filters.archivedRange"
              type="datetimerange"
              range-separator="至"
              start-placeholder="归档开始时间"
              end-placeholder="归档结束时间"
            />
          </el-form-item>
        </template>

        <el-form-item class="filter-actions">
          <el-button
            type="primary"
            native-type="submit"
          >
            查询
          </el-button>
          <el-button @click="handleReset">
            重置
          </el-button>
          <el-button
            text
            type="primary"
            @click="showAdvanced = !showAdvanced"
          >
            {{ showAdvanced ? '收起筛选' : '展开更多筛选' }}
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card
      class="table-card"
      shadow="never"
    >
      <div class="table-toolbar">
        <span class="result-count">共 {{ total }} 条档案</span>
        <el-button
          v-perm="'archive:create'"
          type="primary"
          @click="goCreate"
        >
          业务登记
        </el-button>
      </div>

      <el-table
        v-loading="loading"
        :data="list"
        stripe
        @sort-change="handleSortChange"
      >
        <el-table-column
          prop="policy_number"
          label="保单编号"
          min-width="130"
        />
        <el-table-column
          prop="contract_name"
          label="合同名称"
          min-width="150"
          show-overflow-tooltip
        />
        <el-table-column
          label="文件类别"
          width="100"
        >
          <template #default="{ row }">
            <CategoryTag :category="row.category" />
          </template>
        </el-table-column>
        <el-table-column
          prop="file_ext"
          label="格式"
          width="80"
        />
        <el-table-column
          prop="status"
          label="状态"
          width="100"
        >
          <template #default="{ row }">
            <ArchiveStatusTag :status="row.status" />
          </template>
        </el-table-column>
        <el-table-column
          prop="policyholder_name"
          label="投保人"
          min-width="100"
        />
        <el-table-column
          prop="insured_name"
          label="被保险人"
          min-width="100"
        />
        <el-table-column
          prop="product_name"
          label="险种"
          min-width="110"
        />
        <el-table-column
          prop="registered_by_name"
          label="登记人"
          min-width="100"
        />
        <el-table-column
          prop="registered_at"
          label="登记时间"
          width="170"
          sortable="custom"
        >
          <template #default="{ row }">
            {{ formatDateTime(row.registered_at) }}
          </template>
        </el-table-column>
        <el-table-column
          prop="archived_at"
          label="归档时间"
          width="170"
          sortable="custom"
        >
          <template #default="{ row }">
            {{ formatDateTime(row.archived_at, '—') }}
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="200"
          fixed="right"
        >
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              @click="goDetail(row)"
            >
              详情
            </el-button>
            <el-button
              v-perm="'file:preview'"
              link
              type="primary"
              :disabled="!row.can_preview"
              @click="openPreview(row)"
            >
              预览
            </el-button>
            <el-button
              v-perm="'file:download'"
              link
              type="primary"
              :disabled="!row.can_download"
              @click="handleDownload(row)"
            >
              下载
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="没有符合条件的结果" />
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

    <ArchivePreviewDialog
      v-model="previewVisible"
      :archive="previewArchive"
    />
  </div>
</template>

<script setup>
import { onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { downloadArchive, listArchives, listRegistrars } from '@/api/archives'
import { listProducts } from '@/api/products'
import ArchivePreviewDialog from '@/components/ArchivePreviewDialog.vue'
import ArchiveStatusTag from '@/components/ArchiveStatusTag.vue'
import CategoryTag from '@/components/CategoryTag.vue'
import { ARCHIVE_STATUS_OPTIONS, PAGE_SIZES } from '@/utils/constants'
import { saveBlob } from '@/utils/download'
import { formatDateTime } from '@/utils/formatting'
import {
  buildListParams,
  buildRouteQuery,
  createDefaultFilters,
  queryToFilters,
  queryToPagination,
} from '@/views/archiveListQuery'

const route = useRoute()
const router = useRouter()

const filters = reactive(createDefaultFilters())
const products = ref([])
const registrars = ref([])
const list = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const sortBy = ref('registered_at')
const sortOrder = ref('desc')
const loading = ref(false)
const showAdvanced = ref(false)
const previewVisible = ref(false)
const previewArchive = ref(null)

let lastQueryKey = ''

function currentPagination() {
  return {
    page: page.value,
    pageSize: pageSize.value,
    sortBy: sortBy.value,
    sortOrder: sortOrder.value,
  }
}

function applyRouteQuery() {
  Object.assign(filters, queryToFilters(route.query))
  const pagination = queryToPagination(route.query)
  page.value = pagination.page
  pageSize.value = pagination.pageSize
  sortBy.value = pagination.sortBy
  sortOrder.value = pagination.sortOrder
}

async function syncRoute() {
  const query = buildRouteQuery(filters, currentPagination())
  lastQueryKey = JSON.stringify(query)
  await router.replace({ query })
}

async function loadOptions() {
  const [productList, registrarList] = await Promise.all([
    listProducts().catch(() => []),
    listRegistrars().catch(() => []),
  ])
  products.value = Array.isArray(productList) ? productList : []
  registrars.value = Array.isArray(registrarList) ? registrarList : []
}

async function fetchList() {
  loading.value = true
  try {
    const params = buildListParams(filters, currentPagination())
    const data = await listArchives(params)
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
  await syncRoute()
  await fetchList()
}

async function handleReset() {
  Object.assign(filters, createDefaultFilters())
  page.value = 1
  pageSize.value = 20
  sortBy.value = 'registered_at'
  sortOrder.value = 'desc'
  await syncRoute()
  await fetchList()
}

async function handleSortChange({ prop, order }) {
  if (prop === 'registered_at' || prop === 'archived_at') {
    if (!order) {
      sortBy.value = 'registered_at'
      sortOrder.value = 'desc'
    } else {
      sortBy.value = prop
      sortOrder.value = order === 'ascending' ? 'asc' : 'desc'
    }
  }
  page.value = 1
  await syncRoute()
  await fetchList()
}

async function handlePageChange(nextPage) {
  page.value = nextPage
  await syncRoute()
  await fetchList()
}

async function handleSizeChange(nextSize) {
  pageSize.value = nextSize
  page.value = 1
  await syncRoute()
  await fetchList()
}

function goCreate() {
  router.push('/registration')
}

function goDetail(row) {
  router.push(`/archives/${row.id}`)
}

function openPreview(row) {
  previewArchive.value = row
  previewVisible.value = true
}

async function handleDownload(row) {
  try {
    const response = await downloadArchive(row.id)
    const filename = row.contract_name
      ? `${row.contract_name}.${row.file_ext}`
      : `archive.${row.file_ext}`
    saveBlob(response.data, filename)
  } catch {
    // 错误提示已由请求拦截器统一处理
  }
}

watch(
  () => route.query,
  async () => {
    if (route.name !== 'Archives') return
    const key = JSON.stringify(route.query)
    if (key === lastQueryKey) return
    applyRouteQuery()
    await fetchList()
  },
)

onMounted(async () => {
  applyRouteQuery()
  await Promise.all([loadOptions(), fetchList()])
})
</script>

<style scoped>
.archive-list-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.filter-card :deep(.el-card__body) {
  padding-bottom: 4px;
}
.filter-form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
}
.policy-number-input {
  width: 170px;
}
.mode-select {
  width: 86px;
  margin-left: 8px;
}
.status-select {
  width: 200px;
}
.product-select,
.registrar-select {
  width: 160px;
}
.filter-actions {
  margin-left: auto;
}
.table-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.result-count {
  font-size: 13px;
  color: var(--muted);
}
.table-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
