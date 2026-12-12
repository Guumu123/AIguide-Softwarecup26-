<script setup lang="ts">
// 游客运营分析页：筛选历史样例数据，并展示 KPI、趋势、景点、消费和客群。
import type { EChartsOption } from "echarts";
import { computed, reactive, ref, watch } from "vue";
import {
  getTourismAttractions,
  getTourismMeta,
  getTourismOverview,
  getTourismProfiles,
  getTourismQuality,
  getTourismSpending,
  getTourismTrends
} from "../api";
import EChart from "../components/EChart.vue";
import MetricCard from "../components/MetricCard.vue";
import { markRefreshed, usePageRefresh } from "../refresh";
import type {
  Kpi,
  TourismAttractions,
  TourismFilterQuery,
  TourismMeta,
  TourismOverview,
  TourismProfiles,
  TourismQuality,
  TourismSpending,
  TourismTrend
} from "../types";

const props = defineProps<{ moduleKey: string }>();

const meta = ref<TourismMeta>();
const overview = ref<TourismOverview>();
const trends = ref<TourismTrend>();
const attractions = ref<TourismAttractions>();
const spending = ref<TourismSpending>();
const profiles = ref<TourismProfiles>();
const quality = ref<TourismQuality>();
const qualityVisible = ref(false);
const loading = ref(true);
const error = ref("");
let requestId = 0;
let timer: number | undefined;

// 页面筛选条件；变化后会防抖触发一组并行查询。
const filters = reactive<{
  dateRange: [string, string] | null;
  attractionId: string | null;
  attractionType: string | null;
  ageBand: string | null;
  gender: string | null;
  groupSize: number | null;
}>({
  dateRange: null,
  attractionId: null,
  attractionType: null,
  ageBand: null,
  gender: null,
  groupSize: null
});

const numberFormat = new Intl.NumberFormat("zh-CN", {
  maximumFractionDigits: 2
});

function formatNumber(value: number | null | undefined) {
  return value === null || value === undefined
    ? "—"
    : numberFormat.format(value);
}

function formatPercent(value: number | null | undefined) {
  return value === null || value === undefined
    ? "—"
    : `${(value * 100).toFixed(1)}%`;
}

function buildQuery(): TourismFilterQuery {
  const query: TourismFilterQuery = {};
  if (filters.dateRange) {
    query.date_from = filters.dateRange[0];
    query.date_to = filters.dateRange[1];
  }
  if (filters.attractionId) query.attraction_id = filters.attractionId;
  if (filters.attractionType) query.attraction_type = filters.attractionType;
  if (filters.ageBand) query.age_band = filters.ageBand;
  if (filters.gender) query.gender = filters.gender;
  if (filters.groupSize !== null) query.group_size = filters.groupSize;
  return query;
}

async function loadAll() {
  // 并行加载 5 个分析接口，并用 requestId 丢弃过期响应。
  const current = ++requestId;
  loading.value = true;
  error.value = "";
  const query = buildQuery();
  try {
    const [nextOverview, nextTrends, nextAttractions, nextSpending, nextProfiles] =
      await Promise.all([
        getTourismOverview(query),
        getTourismTrends(query),
        getTourismAttractions(query, 50),
        getTourismSpending(query),
        getTourismProfiles(query)
      ]);
    if (current !== requestId) return;
    overview.value = nextOverview;
    trends.value = nextTrends;
    attractions.value = nextAttractions;
    spending.value = nextSpending;
    profiles.value = nextProfiles;
  } catch (reason) {
    if (current !== requestId) return;
    error.value = reason instanceof Error ? reason.message : "游客运营数据加载失败";
  } finally {
    if (current === requestId) loading.value = false;
  }
}

async function loadMeta() {
  // 筛选项和质量报告只在页面初始化时加载。
  try {
    const [nextMeta, nextQuality] = await Promise.all([
      getTourismMeta(),
      getTourismQuality()
    ]);
    meta.value = nextMeta;
    quality.value = nextQuality;
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "筛选项加载失败";
  }
}

function scheduleLoad() {
  // 筛选连续变化时延迟 300 ms，避免每输入一次就发起请求。
  window.clearTimeout(timer);
  timer = window.setTimeout(() => {
    void loadAll().then(() => markRefreshed(props.moduleKey));
  }, 300);
}

function resetFilters() {
  // 清空所有筛选条件，回到默认全年全量视图。
  filters.dateRange = null;
  filters.attractionId = null;
  filters.attractionType = null;
  filters.ageBand = null;
  filters.gender = null;
  filters.groupSize = null;
}

watch(filters, scheduleLoad, { deep: true });

async function load() {
  // 加载筛选项与分析数据；首次进入与右上角刷新走同一条路径。
  await loadMeta();
  await loadAll();
}

usePageRefresh(() => props.moduleKey, load);

const kpis = computed<Kpi[]>(() => {
  if (!overview.value) return [];
  return [
    {
      key: "tourist_count",
      label: "游客数",
      value: overview.value.tourist_count,
      unit: "人",
      delta: 0,
      delta_label: "去重游客"
    },
    {
      key: "record_count",
      label: "游览记录",
      value: overview.value.record_count,
      unit: "条",
      delta: 0,
      delta_label: "当前筛选样本"
    },
    {
      key: "avg_satisfaction",
      label: "平均满意度",
      value: overview.value.avg_satisfaction ?? 0,
      unit: "/5",
      delta: 0,
      delta_label: "2-5 分口径"
    },
    {
      key: "avg_total_cost",
      label: "次均消费",
      value: overview.value.avg_total_cost ?? 0,
      unit: "元",
      delta: 0,
      delta_label: "未换算人均"
    }
  ];
});

const trendOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: "axis" },
  legend: { top: 0, right: 8 },
  grid: { left: 50, right: 42, top: 46, bottom: 28 },
  xAxis: {
    type: "category",
    data: trends.value?.points.map((item) => item.period) || [],
    axisLine: { lineStyle: { color: "#bed8d2" } },
    axisLabel: { color: "#5f7774" }
  },
  yAxis: [
    {
      type: "value",
      name: "记录数",
      splitLine: { lineStyle: { color: "#e5efec" } },
      axisLabel: { color: "#5f7774" }
    },
    {
      type: "value",
      name: "满意度",
      min: 2,
      max: 5,
      splitLine: { show: false },
      axisLabel: { color: "#5f7774" }
    }
  ],
  series: [
    {
      name: "记录数",
      type: "bar",
      barWidth: 18,
      itemStyle: { color: "#0f766e", borderRadius: [6, 6, 0, 0] },
      data: trends.value?.points.map((item) => item.record_count) || []
    },
    {
      name: "平均满意度",
      type: "line",
      yAxisIndex: 1,
      smooth: true,
      symbolSize: 7,
      lineStyle: { color: "#f59e0b", width: 3 },
      itemStyle: { color: "#f59e0b" },
      data: trends.value?.points.map((item) => item.avg_satisfaction) || []
    }
  ]
}));

const topAttractionsOption = computed<EChartsOption>(() => {
  const items = [...(attractions.value?.items || [])].slice(0, 10).reverse();
  return {
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (params) => {
        const first = Array.isArray(params) ? params[0] : params;
        const index = Number(first?.dataIndex ?? 0);
        const item = items[index];
        return item
          ? `${item.attraction_name}<br/>记录数：${formatNumber(
              item.record_count
            )}<br/>满意度：${formatNumber(item.avg_satisfaction)} / 5`
          : "";
      }
    },
    grid: { left: 118, right: 30, top: 12, bottom: 22 },
    xAxis: {
      type: "value",
      splitLine: { lineStyle: { color: "#e5efec" } },
      axisLabel: { color: "#5f7774" }
    },
    yAxis: {
      type: "category",
      data: items.map((item) => item.attraction_name),
      axisLabel: {
        color: "#5f7774",
        width: 108,
        overflow: "truncate"
      },
      axisLine: { show: false },
      axisTick: { show: false }
    },
    series: [
      {
        name: "记录数",
        type: "bar",
        barWidth: 14,
        itemStyle: { color: "#14b8a6", borderRadius: [0, 7, 7, 0] },
        data: items.map((item) => item.record_count)
      }
    ]
  };
});

const spendingOption = computed<EChartsOption>(() => ({
  tooltip: {
    trigger: "item",
    formatter: (params) => {
      const item = params as { name: string; value: number; percent: number };
      return `${item.name}<br/>金额：${formatNumber(item.value)} 元<br/>占比：${item.percent}%`;
    }
  },
  legend: { bottom: 0, left: "center" },
  series: [
    {
      type: "pie",
      radius: ["42%", "68%"],
      center: ["50%", "44%"],
      avoidLabelOverlap: true,
      itemStyle: { borderColor: "#ffffff", borderWidth: 2 },
      label: { color: "#5f7774", formatter: "{b}\n{d}%" },
      data:
        spending.value?.items[0]?.components.map((item) => ({
          name: item.label,
          value: item.amount
        })) || []
    }
  ]
}));

const profileOption = computed<EChartsOption>(() => {
  const items = profiles.value?.blocks.age_band || [];
  return {
    tooltip: { trigger: "axis" },
    legend: { top: 0, right: 8 },
    grid: { left: 44, right: 42, top: 44, bottom: 26 },
    xAxis: {
      type: "category",
      data: items.map((item) => item.segment),
      axisLine: { lineStyle: { color: "#bed8d2" } },
      axisLabel: { color: "#5f7774" }
    },
    yAxis: [
      {
        type: "value",
        name: "满意度",
        min: 2,
        max: 5,
        splitLine: { lineStyle: { color: "#e5efec" } },
        axisLabel: { color: "#5f7774" }
      },
      {
        type: "value",
        name: "次均消费",
        splitLine: { show: false },
        axisLabel: { color: "#5f7774" }
      }
    ],
    series: [
      {
        name: "满意度",
        type: "bar",
        barWidth: 18,
        itemStyle: { color: "#0f766e", borderRadius: [6, 6, 0, 0] },
        data: items.map((item) => item.avg_satisfaction)
      },
      {
        name: "次均消费",
        type: "line",
        yAxisIndex: 1,
        smooth: true,
        symbolSize: 7,
        lineStyle: { color: "#f59e0b", width: 3 },
        itemStyle: { color: "#f59e0b" },
        data: items.map((item) => item.avg_total_cost)
      }
    ]
  };
});

const qualitySummary = computed(() => {
  const data = quality.value;
  if (!data) return "";
  return [
    `批次 ${data.batch_id || "—"}`,
    `原始 ${formatNumber(data.counts.raw_row_count)} 条 / 事实 ${formatNumber(
      data.counts.fact_row_count
    )} 条`,
    `重复键 ${formatNumber(data.counts.duplicate_key_groups)} 组 / ${formatNumber(
      data.counts.duplicate_key_rows
    )} 条`,
    `介绍文本 ${formatNumber(data.counts.unique_contents)} 条唯一 / ${formatNumber(
      data.counts.variants
    )} 个维表记录`,
    `类型冲突 ${formatNumber(data.counts.type_conflicts)} 个`
  ].join(" · ");
});
</script>

<template>
  <div v-loading="loading" class="page-stack tourism-page">
    <el-alert
      v-if="error"
      :title="error"
      type="error"
      show-icon
      :closable="false"
    />

    <div class="source-line tourism-source">
      <el-tag type="warning" effect="plain">历史样例数据</el-tag>
      <span v-if="overview">
        数据时间 {{ overview.data_period || "—" }} · 当前筛选
        {{ formatNumber(overview.record_count) }} 条 /
        {{ formatNumber(overview.tourist_count) }} 人
      </span>
      <el-button text type="primary" @click="qualityVisible = true">
        查看质量报告
      </el-button>
    </div>

    <el-alert
      v-if="overview?.warning"
      :title="overview.warning"
      type="warning"
      show-icon
      :closable="false"
    />

    <el-card shadow="never" class="panel tourism-filter-card">
      <div class="filter-grid">
        <label>
          <span>日期范围</span>
          <el-date-picker
            v-model="filters.dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            range-separator="至"
            clearable
          />
        </label>
        <label>
          <span>景点</span>
          <el-select
            v-model="filters.attractionId"
            clearable
            filterable
            placeholder="全部景点"
          >
            <el-option
              v-for="item in meta?.attractions || []"
              :key="item.attraction_id"
              :label="`${item.attraction_name} (${item.record_count})`"
              :value="item.attraction_id"
            />
          </el-select>
        </label>
        <label>
          <span>景点类型</span>
          <el-select
            v-model="filters.attractionType"
            clearable
            placeholder="全部类型"
          >
            <el-option
              v-for="item in meta?.attraction_types || []"
              :key="item"
              :label="item"
              :value="item"
            />
          </el-select>
        </label>
        <label>
          <span>年龄段</span>
          <el-select v-model="filters.ageBand" clearable placeholder="全部年龄">
            <el-option
              v-for="item in meta?.age_bands || []"
              :key="item"
              :label="item"
              :value="item"
            />
          </el-select>
        </label>
        <label>
          <span>性别</span>
          <el-select v-model="filters.gender" clearable placeholder="全部性别">
            <el-option
              v-for="item in meta?.genders || []"
              :key="item"
              :label="item"
              :value="item"
            />
          </el-select>
        </label>
        <label>
          <span>同行人数</span>
          <el-select
            v-model="filters.groupSize"
            clearable
            placeholder="全部规模"
          >
            <el-option
              v-for="item in meta?.group_sizes || []"
              :key="item"
              :label="`${item} 人`"
              :value="item"
            />
          </el-select>
        </label>
      </div>
      <div class="filter-actions">
        <el-button @click="resetFilters">重置筛选</el-button>
        <el-button type="primary" plain @click="loadAll">刷新数据</el-button>
      </div>
    </el-card>

    <div v-if="overview" class="metric-grid">
      <MetricCard v-for="item in kpis" :key="item.key" :item="item" />
    </div>

    <div v-if="trends" class="content-grid">
      <el-card shadow="never" class="panel span-2">
        <template #header>
          <div class="panel-head">
            <div>
              <h3>月度客流与满意度</h3>
              <p>记录数来自当前筛选；满意度为 2-5 分记录加权均值</p>
            </div>
            <el-tag effect="plain">2025 历史样例</el-tag>
          </div>
        </template>
        <EChart
          v-if="trends.points.length"
          :option="trendOption"
          height="310px"
        />
        <el-empty v-else description="当前筛选无趋势数据" />
      </el-card>

      <el-card shadow="never" class="panel">
        <template #header>
          <div class="panel-head">
            <div>
              <h3>热门景点 TOP 10</h3>
              <p>按当前筛选样本量排序，不代表真实市场份额</p>
            </div>
          </div>
        </template>
        <EChart
          v-if="attractions?.items.length"
          :option="topAttractionsOption"
          height="310px"
        />
        <el-empty v-else description="当前筛选无景点数据" />
      </el-card>
    </div>

    <div v-if="profiles" class="content-grid">
      <el-card shadow="never" class="panel">
        <template #header>
          <div class="panel-head">
            <div>
              <h3>消费结构</h3>
              <p>门票、餐饮、购物、交通、娱乐的记录金额占比</p>
            </div>
          </div>
        </template>
        <EChart
          v-if="spending?.items.length"
          :option="spendingOption"
          height="280px"
        />
        <el-empty v-else description="当前筛选无消费数据" />
      </el-card>

      <el-card shadow="never" class="panel span-2">
        <template #header>
          <div class="panel-head">
            <div>
              <h3>年龄客群差异</h3>
              <p>年龄段满意度与次均消费；样本不足时只作观察</p>
            </div>
          </div>
        </template>
        <EChart
          v-if="profiles.blocks.age_band.length"
          :option="profileOption"
          height="280px"
        />
        <el-empty v-else description="当前筛选无客群数据" />
      </el-card>
    </div>

    <el-card v-if="attractions" shadow="never" class="panel">
      <template #header>
        <div class="panel-head">
          <div>
            <h3>景点经营明细</h3>
            <p>
              共 {{ formatNumber(attractions.total) }} 个景点；<30 条样本会标记提示
            </p>
          </div>
          <el-tag type="warning" effect="plain">
            次均消费 {{ formatNumber(overview?.avg_total_cost) }} 元
          </el-tag>
        </div>
      </template>
      <el-table :data="attractions.items" stripe style="width: 100%">
        <el-table-column type="index" label="#" width="48" />
        <el-table-column prop="attraction_name" label="景点" min-width="180">
          <template #default="{ row }">
            <div class="attraction-name">
              <span>{{ row.attraction_name }}</span>
              <el-tag
                v-if="!row.sample_sufficient"
                type="warning"
                size="small"
                effect="plain"
              >
                样本较少
              </el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="canonical_type" label="类型" min-width="150">
          <template #default="{ row }">
            <span>{{ row.canonical_type }}</span>
            <el-tooltip
              v-if="row.type_conflict"
              content="该景点存在多个类型候选，当前采用样本最多的类型"
              placement="top"
            >
              <el-tag type="warning" size="small" effect="plain">冲突</el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column prop="record_count" label="记录数" width="96" sortable />
        <el-table-column prop="tourist_count" label="游客数" width="96" />
        <el-table-column label="样本占比" width="100">
          <template #default="{ row }">{{ formatPercent(row.sample_share) }}</template>
        </el-table-column>
        <el-table-column label="满意度" width="92">
          <template #default="{ row }">
            {{ formatNumber(row.avg_satisfaction) }}
          </template>
        </el-table-column>
        <el-table-column label="低满意度" width="108">
          <template #default="{ row }">
            {{ formatPercent(row.low_satisfaction_rate) }}
          </template>
        </el-table-column>
        <el-table-column label="平均停留" width="96">
          <template #default="{ row }">
            {{ formatNumber(row.avg_stay_duration) }} h
          </template>
        </el-table-column>
        <el-table-column label="次均消费" width="108">
          <template #default="{ row }">
            {{ formatNumber(row.avg_total_cost) }} 元
          </template>
        </el-table-column>
        <el-table-column label="免费门票" width="98">
          <template #default="{ row }">
            {{ formatPercent(row.free_ticket_rate) }}
          </template>
        </el-table-column>
        <el-table-column label="二次消费" width="102">
          <template #default="{ row }">
            {{ formatPercent(row.secondary_spend_ratio) }}
          </template>
        </el-table-column>
      </el-table>
      <div class="table-foot">
        当前页 {{ attractions.items.length }} 条，共
        {{ formatNumber(attractions.total) }} 个景点。
      </div>
    </el-card>

    <el-card shadow="never" class="panel quality-card">
      <template #header>
        <div class="panel-head">
          <div>
            <h3>数据质量与口径</h3>
            <p>本页只展示历史样例，不接入数字人实时服务指标</p>
          </div>
          <el-tag
            v-if="quality?.checks.length && quality.checks.every((item) => item.passed)"
            type="success"
          >
            质量检查通过
          </el-tag>
        </div>
      </template>
      <p class="quality-summary">{{ qualitySummary }}</p>
      <div class="quality-notes">
        <span>满意度口径 2-5 分</span>
        <span>消费口径为次均，不是人均</span>
        <span>低满意度为 satisfaction ≤ 3</span>
        <span>景点热度仅指样例样本热度</span>
      </div>
    </el-card>

    <el-dialog
      v-model="qualityVisible"
      title="游客行为数据质量报告"
      width="min(780px, 92vw)"
    >
      <template v-if="quality">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="批次">
            {{ quality.batch_id || "—" }}
          </el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ quality.status }}
          </el-descriptions-item>
          <el-descriptions-item label="原始 / 事实">
            {{ formatNumber(quality.counts.raw_row_count) }} /
            {{ formatNumber(quality.counts.fact_row_count) }}
          </el-descriptions-item>
          <el-descriptions-item label="游客 / 景点">
            {{ formatNumber(quality.counts.tourist_count) }} /
            {{ formatNumber(quality.counts.attraction_count) }}
          </el-descriptions-item>
          <el-descriptions-item label="重复键">
            {{ formatNumber(quality.counts.duplicate_key_groups) }} 组 /
            {{ formatNumber(quality.counts.duplicate_key_rows) }} 条
          </el-descriptions-item>
          <el-descriptions-item label="文本唯一 / 维表">
            {{ formatNumber(quality.counts.unique_contents) }} /
            {{ formatNumber(quality.counts.variants) }}
          </el-descriptions-item>
        </el-descriptions>
        <el-alert
          v-if="quality.type_conflicts.length"
          class="quality-alert"
          type="warning"
          show-icon
          :closable="false"
          title="存在景点类型冲突"
          :description="
            quality.type_conflicts
              .map(
                (item) =>
                  `${item.attraction_name}：${item.candidates
                    .map((candidate) => `${candidate.type}(${candidate.count})`)
                    .join(' / ')}`
              )
              .join('；')
          "
        />
        <el-table :data="quality.checks" size="small" max-height="360">
          <el-table-column prop="check_id" label="检查项" width="150" />
          <el-table-column prop="severity" label="级别" width="84" />
          <el-table-column prop="title" label="说明" min-width="180" />
          <el-table-column prop="actual" label="实际值" min-width="140" />
          <el-table-column label="结果" width="76">
            <template #default="{ row }">
              <el-tag :type="row.passed ? 'success' : 'danger'" size="small">
                {{ row.passed ? "通过" : "未通过" }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </template>
      <el-empty v-else description="尚未生成质量报告" />
    </el-dialog>
  </div>
</template>

<style scoped>
.tourism-page {
  gap: 16px;
}

.tourism-source {
  flex-wrap: wrap;
}

.tourism-source .el-button {
  margin-left: auto;
}

.tourism-filter-card :deep(.el-card__body) {
  padding: 14px 18px;
}

.filter-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px;
}

.filter-grid label {
  display: grid;
  gap: 6px;
  min-width: 0;
}

.filter-grid label > span {
  color: var(--muted);
  font-size: 11px;
}

.filter-grid :deep(.el-select),
.filter-grid :deep(.el-date-editor) {
  width: 100%;
}

.filter-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}

.attraction-name {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.table-foot {
  margin-top: 12px;
  color: var(--muted);
  font-size: 12px;
}

.quality-summary {
  margin: 0 0 12px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.8;
}

.quality-notes {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.quality-notes span {
  padding: 5px 9px;
  border-radius: 999px;
  color: #0f766e;
  background: #ecfdf5;
  font-size: 11px;
}

.quality-alert {
  margin: 14px 0;
}

@media (max-width: 1180px) {
  .filter-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .tourism-source .el-button {
    margin-left: 0;
  }

  .filter-grid {
    grid-template-columns: 1fr;
  }

  .filter-actions {
    justify-content: flex-start;
  }
}
</style>
