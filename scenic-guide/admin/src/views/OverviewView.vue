<script setup lang="ts">
// 数据总览页：展示关键指标、服务趋势、热门问题和最近对话。
import type { EChartsOption } from "echarts";
import { computed, ref } from "vue";
import { getOverview } from "../api";
import EChart from "../components/EChart.vue";
import MetricCard from "../components/MetricCard.vue";
import { usePageRefresh } from "../refresh";
import type { OverviewData } from "../types";

const props = defineProps<{ moduleKey: string }>();

const data = ref<OverviewData>();
const loading = ref(true);
const error = ref("");

const trendOption = computed<EChartsOption>(() => ({
  // 服务人次、问答轮次和满意度共用一张双轴趋势图。
  tooltip: { trigger: "axis" },
  legend: { top: 0, right: 8 },
  grid: { left: 44, right: 24, top: 48, bottom: 26 },
  xAxis: {
    type: "category",
    data: data.value?.trend.map((item) => item.date) || [],
    axisLine: { lineStyle: { color: "#bed8d2" } },
    axisLabel: { color: "#5f7774" }
  },
  yAxis: [
    {
      type: "value",
      name: "人次 / 轮次",
      splitLine: { lineStyle: { color: "#e5efec" } },
      axisLabel: { color: "#5f7774" }
    },
    {
      type: "value",
      name: "满意度",
      min: 3.5,
      max: 5,
      splitLine: { show: false },
      axisLabel: { color: "#5f7774" }
    }
  ],
  series: [
    {
      name: "服务人次",
      type: "bar",
      barWidth: 18,
      itemStyle: { color: "#0f766e", borderRadius: [6, 6, 0, 0] },
      data: data.value?.trend.map((item) => item.service_count) || []
    },
    {
      name: "问答轮次",
      type: "line",
      smooth: true,
      symbolSize: 7,
      lineStyle: { color: "#f59e0b", width: 3 },
      itemStyle: { color: "#f59e0b" },
      data: data.value?.trend.map((item) => item.turn_count) || []
    },
    {
      name: "满意度",
      type: "line",
      yAxisIndex: 1,
      smooth: true,
      symbolSize: 6,
      lineStyle: { color: "#14b8a6", type: "dashed" },
      itemStyle: { color: "#14b8a6" },
      data: data.value?.trend.map((item) => item.satisfaction) || []
    }
  ]
}));

async function load() {
  // 加载总览数据；首次进入与右上角刷新走同一条路径。
  loading.value = true;
  error.value = "";
  try {
    data.value = await getOverview();
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "加载失败";
  } finally {
    loading.value = false;
  }
}

usePageRefresh(() => props.moduleKey, load);
</script>

<template>
  <div v-loading="loading" class="page-stack">
    <el-alert
      v-if="error"
      :title="error"
      type="error"
      show-icon
      :closable="false"
    />
    <div v-else-if="data" class="source-line">
      <el-tag :type="data.source === 'sample' ? 'warning' : 'success'" effect="plain">
        {{ data.source === "sample" ? "样例数据" : "本地实时数据" }}
      </el-tag>
      <span v-if="data.source === 'sample'">
        尚无真实对话，当前数值来自演示数据集。
      </span>
      <span v-else>来自 SQLite 中的真实问答与语音延迟记录。</span>
    </div>

    <div v-if="data" class="metric-grid">
      <MetricCard v-for="item in data.kpis" :key="item.key" :item="item" />
    </div>

    <div v-if="data" class="content-grid">
      <el-card shadow="never" class="panel span-2">
        <template #header>
          <div class="panel-head">
            <div>
              <h3>一周服务趋势</h3>
              <p>服务人次、问答轮次与满意度估算</p>
            </div>
            <el-tag effect="plain">近 7 天</el-tag>
          </div>
        </template>
        <EChart :option="trendOption" height="310px" />
      </el-card>

      <el-card shadow="never" class="panel">
        <template #header><h3>热门问答</h3></template>
        <ol class="rank-list">
          <li v-for="(item, index) in data.hot_questions" :key="item.question">
            <span class="rank">{{ index + 1 }}</span>
            <span>{{ item.question }}</span>
            <strong>{{ item.count }}</strong>
          </li>
        </ol>
      </el-card>
    </div>

    <el-card v-if="data" shadow="never" class="panel">
      <template #header>
        <div class="panel-head">
          <div>
            <h3>最近对话</h3>
            <p>用于快速检查问答质量、打断与首音频延迟</p>
          </div>
          <el-button>进入对话管理</el-button>
        </div>
      </template>
      <el-table :data="data.recent_conversations" style="width: 100%">
        <el-table-column prop="time" label="时间" width="110" />
        <el-table-column prop="question" label="游客问题" min-width="240" />
        <el-table-column prop="mode" label="输入" width="90">
          <template #default="{ row }">
            <el-tag :type="row.mode === 'voice' ? 'success' : 'info'" effect="plain">
              {{ row.mode === "voice" ? "语音" : "文本" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="emotion" label="情绪" width="90" />
        <el-table-column prop="first_audio_ms" label="首音频" width="110">
          <template #default="{ row }">
            {{ row.first_audio_ms ? `${row.first_audio_ms} ms` : "—" }}
          </template>
        </el-table-column>
        <el-table-column prop="interrupted" label="打断" width="80">
          <template #default="{ row }">{{ row.interrupted ? "是" : "否" }}</template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>
