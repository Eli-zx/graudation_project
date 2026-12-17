<template>
  <div class="stats-page">
    <div class="page-hero">
      <div>
        <p class="page-hero__eyebrow">
          OVERVIEW
        </p>
        <h2 class="page-hero__title">
          归档业务总览
        </h2>
        <p class="page-hero__sub">
          按登记时间、险种与趋势窗口汇总合同档案的归档进展与分布
        </p>
      </div>
      <div class="page-hero__meta">
        四维统计 · 支持下钻与明细导出
      </div>
    </div>

    <el-card
      shadow="never"
      class="filter-card"
    >
      <el-form
        :inline="true"
        @submit.prevent="handleSearch"
      >
        <el-form-item label="登记时间">
          <el-date-picker
            v-model="filters.dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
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
        <el-form-item label="趋势月数">
          <el-select
            v-model="filters.months"
            class="months-select"
          >
            <el-option
              v-for="month in MONTH_OPTIONS"
              :key="month"
              :label="`近 ${month} 个月`"
              :value="month"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            native-type="submit"
          >
            查询
          </el-button>
          <el-button
            v-perm="'stats:export'"
            :loading="exporting"
            @click="handleExport"
          >
            导出明细
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-row
      :gutter="16"
      class="card-row"
    >
      <el-col
        v-for="card in statusCards"
        :key="card.status"
        :xs="12"
        :sm="12"
        :md="6"
      >
        <el-card
          shadow="never"
          class="stat-card"
          :class="`stat-card--${card.status}`"
          @click="goDrilldown(buildStatusDrilldown(card.status))"
        >
          <div class="stat-card-top">
            <span class="stat-label">{{ card.label }}</span>
            <span class="stat-dot" />
          </div>
          <div class="stat-value">
            {{ card.count }}
          </div>
          <div class="stat-foot">
            {{ card.status === 'pending_archive' ? '待业务归档确认' : card.status === 'pending_correction' ? '已退回待补正' : card.status === 'archived' ? '已完成归档' : '已作废档案' }}
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row
      :gutter="16"
      class="chart-row"
    >
      <el-col
        :xs="24"
        :lg="12"
      >
        <el-card shadow="never">
          <template #header>
            <div class="chart-head">
              <span class="chart-title">归档状态分布</span>
              <span class="chart-sub">各状态档案数量占比</span>
            </div>
          </template>
          <EChart
            :option="statusOption"
            :loading="loading"
            height="320px"
            @chart-click="handleStatusChartClick"
          />
        </el-card>
      </el-col>
      <el-col
        :xs="24"
        :lg="12"
      >
        <el-card shadow="never">
          <template #header>
            <div class="chart-head">
              <span class="chart-title">险种分布</span>
              <span class="chart-sub">按险种统计档案数量</span>
            </div>
          </template>
          <EChart
            :option="productOption"
            :loading="loading"
            height="320px"
            @chart-click="handleProductChartClick"
          />
        </el-card>
      </el-col>
      <el-col
        :xs="24"
        :lg="12"
      >
        <el-card shadow="never">
          <template #header>
            <div class="chart-head">
              <span class="chart-title">月度登记 / 归档趋势</span>
              <span class="chart-sub">近月登记量与归档量变化</span>
            </div>
          </template>
          <EChart
            :option="monthlyOption"
            :loading="loading"
            height="320px"
            @chart-click="handleMonthlyChartClick"
          />
        </el-card>
      </el-col>
      <el-col
        :xs="24"
        :lg="12"
      >
        <el-card shadow="never">
          <template #header>
            <div class="chart-head">
              <span class="chart-title">业务人员登记量</span>
              <span class="chart-sub">按登记人统计档案数量</span>
            </div>
          </template>
          <EChart
            :option="registrarOption"
            :loading="loading"
            height="320px"
            @chart-click="handleRegistrarChartClick"
          />
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import dayjs from 'dayjs'
import { exportArchives, getDashboard } from '@/api/stats'
import { listProducts } from '@/api/products'
import EChart from '@/components/EChart.vue'
import { ARCHIVE_STATUS, CHART_COLORS } from '@/utils/constants'
import { saveBlob } from '@/utils/download'
import {
  buildMonthlyArchivedDrilldown,
  buildMonthlyRegisteredDrilldown,
  buildProductDrilldown,
  buildRegistrarDrilldown,
  buildStatusDrilldown,
} from '@/utils/drilldown'

const MONTH_OPTIONS = [6, 12, 24]
const AXIS_LABEL = { color: '#6F7A84', fontSize: 11, fontFamily: 'Inter, Microsoft YaHei, sans-serif' }
const SPLIT_LINE = { lineStyle: { color: '#EAE2D4', type: 'dashed' } }
const AXIS_LINE = { lineStyle: { color: '#D8CEBD' } }

const router = useRouter()

const filters = reactive({
  dateRange: null,
  product_id: null,
  months: 12,
})
const products = ref([])
const loading = ref(false)
const exporting = ref(false)
const dashboard = ref({
  by_status: [],
  by_product: [],
  monthly: [],
  by_registrar: [],
})

const statusCards = computed(() => {
  const counts = {}
  for (const item of dashboard.value.by_status || []) {
    counts[item.status] = item.count
  }
  return ['pending_archive', 'pending_correction', 'archived', 'voided'].map((status) => ({
    status,
    label: ARCHIVE_STATUS[status]?.label || status,
    count: counts[status] || 0,
  }))
})

const statusOption = computed(() => {
  const data = (dashboard.value.by_status || []).map((item, index) => ({
    name: item.label,
    value: item.count,
    status: item.status,
    itemStyle: { color: CHART_COLORS[index % CHART_COLORS.length] },
  }))
  return {
    color: CHART_COLORS,
    tooltip: { trigger: 'item', formatter: '{b}: {c}（{d}%）' },
    legend: { bottom: 0, icon: 'circle', itemWidth: 8, itemHeight: 8, textStyle: { color: '#4D5A65', fontSize: 12 } },
    series: [
      {
        name: '归档状态',
        type: 'pie',
        radius: ['48%', '70%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#FFFDF8', borderWidth: 3 },
        label: { color: '#4D5A65', fontSize: 12 },
        data,
      },
    ],
  }
})

const productOption = computed(() => {
  const items = dashboard.value.by_product || []
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(27,51,72,0.04)' } } },
    grid: { left: 48, right: 24, top: 24, bottom: 54 },
    xAxis: {
      type: 'category',
      data: items.map((item) => item.product_name),
      axisLine: AXIS_LINE,
      axisTick: { show: false },
      axisLabel: { ...AXIS_LABEL, interval: 0, rotate: items.length > 6 ? 28 : 0 },
    },
    yAxis: { type: 'value', minInterval: 1, axisLine: { show: false }, axisTick: { show: false }, axisLabel: AXIS_LABEL, splitLine: SPLIT_LINE },
    series: [
      {
        name: '档案数量',
        type: 'bar',
        barMaxWidth: 30,
        itemStyle: { borderRadius: [3, 3, 0, 0] },
        data: items.map((item, index) => ({
          value: item.count,
          product_id: item.product_id,
          itemStyle: { color: CHART_COLORS[index % CHART_COLORS.length] },
        })),
      },
    ],
  }
})

const monthlyOption = computed(() => {
  const items = dashboard.value.monthly || []
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0, icon: 'roundRect', itemWidth: 14, itemHeight: 4, textStyle: { color: '#4D5A65', fontSize: 12 } },
    grid: { left: 48, right: 24, top: 44, bottom: 40 },
    xAxis: { type: 'category', data: items.map((item) => item.month), axisLine: AXIS_LINE, axisTick: { show: false }, axisLabel: AXIS_LABEL },
    yAxis: { type: 'value', minInterval: 1, axisLine: { show: false }, axisTick: { show: false }, axisLabel: AXIS_LABEL, splitLine: SPLIT_LINE },
    series: [
      {
        name: '登记数',
        type: 'line',
        smooth: true,
        symbol: 'circle',
        symbolSize: 5,
        data: items.map((item) => item.registered),
        itemStyle: { color: CHART_COLORS[0] },
        lineStyle: { color: CHART_COLORS[0], width: 2 },
      },
      {
        name: '归档数',
        type: 'line',
        smooth: true,
        symbol: 'circle',
        symbolSize: 5,
        data: items.map((item) => item.archived),
        itemStyle: { color: CHART_COLORS[1] },
        lineStyle: { color: CHART_COLORS[1], width: 2 },
      },
    ],
  }
})

const registrarOption = computed(() => {
  const items = dashboard.value.by_registrar || []
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(27,51,72,0.04)' } } },
    grid: { left: 82, right: 36, top: 24, bottom: 32 },
    xAxis: { type: 'value', minInterval: 1, axisLine: { show: false }, axisTick: { show: false }, axisLabel: AXIS_LABEL, splitLine: SPLIT_LINE },
    yAxis: {
      type: 'category',
      inverse: true,
      data: items.map((item) => item.real_name),
      axisLine: AXIS_LINE,
      axisTick: { show: false },
      axisLabel: { ...AXIS_LABEL, fontSize: 12 },
    },
    series: [
      {
        name: '登记数量',
        type: 'bar',
        barMaxWidth: 18,
        itemStyle: { borderRadius: [0, 3, 3, 0] },
        data: items.map((item, index) => ({
          value: item.count,
          user_id: item.user_id,
          itemStyle: { color: CHART_COLORS[index % CHART_COLORS.length] },
        })),
      },
    ],
  }
})

function buildDashboardParams() {
  const params = { months: filters.months }
  if (filters.product_id !== null && filters.product_id !== undefined) {
    params.product_id = filters.product_id
  }
  if (Array.isArray(filters.dateRange) && filters.dateRange.length === 2) {
    params.date_from = filters.dateRange[0]
    params.date_to = filters.dateRange[1]
  }
  return params
}

function buildExportParams() {
  const params = {}
  if (filters.product_id !== null && filters.product_id !== undefined) {
    params.product_id = filters.product_id
  }
  if (Array.isArray(filters.dateRange) && filters.dateRange.length === 2) {
    params.registered_from = filters.dateRange[0]
    params.registered_to = filters.dateRange[1]
  }
  return params
}

async function fetchDashboard() {
  loading.value = true
  try {
    const data = await getDashboard(buildDashboardParams())
    dashboard.value = {
      by_status: data?.by_status || [],
      by_product: data?.by_product || [],
      monthly: data?.monthly || [],
      by_registrar: data?.by_registrar || [],
    }
  } catch {
    // 错误提示已由请求拦截器统一处理，保留上一次数据
  } finally {
    loading.value = false
  }
}

async function handleSearch() {
  await fetchDashboard()
}

function filenameFromDisposition(disposition, fallback) {
  if (!disposition) return fallback
  const utf8Match = /filename\*=UTF-8''([^;]+)/i.exec(disposition)
  if (utf8Match) {
    try {
      return decodeURIComponent(utf8Match[1])
    } catch {
      return fallback
    }
  }
  const plainMatch = /filename="?([^";]+)"?/i.exec(disposition)
  return plainMatch ? plainMatch[1] : fallback
}

async function handleExport() {
  exporting.value = true
  try {
    const response = await exportArchives(buildExportParams())
    const fallback = `合同档案明细_${dayjs().format('YYYYMMDDHHmmss')}.xlsx`
    const filename = filenameFromDisposition(
      response.headers?.['content-disposition'],
      fallback,
    )
    saveBlob(response.data, filename)
  } catch {
    // 错误提示已由请求拦截器统一处理
  } finally {
    exporting.value = false
  }
}

function goDrilldown(target) {
  router.push(target)
}

function handleStatusChartClick(params) {
  if (params?.data?.status) {
    goDrilldown(buildStatusDrilldown(params.data.status))
  }
}

function handleProductChartClick(params) {
  if (params?.data?.product_id !== undefined) {
    goDrilldown(buildProductDrilldown(params.data.product_id))
  }
}

function handleRegistrarChartClick(params) {
  if (params?.data?.user_id !== undefined) {
    goDrilldown(buildRegistrarDrilldown(params.data.user_id))
  }
}

function handleMonthlyChartClick(params) {
  const month = params?.name
  if (!month) return
  if (String(params.seriesName || '').includes('归档')) {
    goDrilldown(buildMonthlyArchivedDrilldown(month))
  } else {
    goDrilldown(buildMonthlyRegisteredDrilldown(month))
  }
}

onMounted(async () => {
  const [productData] = await Promise.all([
    listProducts(true).catch(() => []),
    fetchDashboard(),
  ])
  products.value = Array.isArray(productData) ? productData : []
})
</script>

<style scoped>
.stats-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.filter-card :deep(.el-card__body) {
  padding: 14px 18px 2px;
}
.filter-card :deep(.el-form-item) {
  margin-bottom: 12px;
  margin-right: 18px;
}
.product-select {
  width: 170px;
}
.months-select {
  width: 130px;
}
.card-row {
  margin-bottom: 0;
  row-gap: 14px;
}
.stat-card {
  cursor: pointer;
  position: relative;
  overflow: hidden;
  transition: transform 0.18s ease, border-color 0.18s ease;
}
.stat-card:hover {
  transform: translateY(-2px);
  border-color: var(--line-strong);
}
.stat-card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 3px;
  background: var(--accent, var(--ink));
}
.stat-card--pending_archive {
  --accent: #b9853f;
}
.stat-card--pending_correction {
  --accent: #b0503d;
}
.stat-card--archived {
  --accent: #3d7868;
}
.stat-card--voided {
  --accent: #64748b;
}
.stat-card :deep(.el-card__body) {
  padding: 18px 20px 16px 22px;
}
.stat-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.stat-label {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--text-2);
}
.stat-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent, var(--ink));
}
.stat-value {
  margin-top: 10px;
  font-family: var(--serif);
  font-size: 34px;
  font-weight: 700;
  line-height: 1.1;
  color: var(--ink);
}
.stat-foot {
  margin-top: 8px;
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.02em;
}
.chart-row {
  row-gap: 16px;
}
.chart-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.chart-title {
  font-family: var(--serif);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.03em;
  color: var(--ink);
}
.chart-sub {
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.04em;
}
</style>
