<script setup lang="ts">
// 游客感受度页：展示正负中性比例、七日趋势、关注点和服务建议。
import type { EChartsOption } from "echarts";
import { ElMessage } from "element-plus";
import { computed, ref } from "vue";
import { getSentiment } from "../api";
import EChart from "../components/EChart.vue";
import { usePageRefresh } from "../refresh";
import type { SentimentData } from "../types";

const props = defineProps<{ moduleKey: string }>();

const data = ref<SentimentData>();
const loading = ref(true);

const trendOption = computed<EChartsOption>(() => ({
  // 七日情感趋势：正向、中性、负向按天堆叠展示。
  tooltip: { trigger: "axis", valueFormatter: (value) => `${Math.round(Number(value) * 100)}%` },
  legend: { top: 0 },
  grid: { left: 44, right: 20, top: 44, bottom: 28 },
  xAxis: {
    type: "category",
    data: data.value?.trend.map((item) => item.date) || [],
    axisLabel: { color: "#5f7774" }
  },
  yAxis: {
    type: "value",
    max: 1,
    axisLabel: { formatter: "{value}", color: "#5f7774" },
    splitLine: { lineStyle: { color: "#e5efec" } }
  },
  series: [
    {
      name: "正向",
      type: "line",
      smooth: true,
      stack: "total",
      areaStyle: { opacity: 0.15 },
      itemStyle: { color: "#0f766e" },
      data: data.value?.trend.map((item) => item.positive) || []
    },
    {
      name: "中性",
      type: "line",
      smooth: true,
      stack: "total",
      areaStyle: { opacity: 0.1 },
      itemStyle: { color: "#94a3b8" },
      data: data.value?.trend.map((item) => item.neutral) || []
    },
    {
      name: "负向",
      type: "line",
      smooth: true,
      stack: "total",
      areaStyle: { opacity: 0.1 },
      itemStyle: { color: "#ef4444" },
      data: data.value?.trend.map((item) => item.negative) || []
    }
  ]
}));

const topicOption = computed<EChartsOption>(() => ({
  // 游客关注点排行：按问题主题聚合轮次数。
  tooltip: { trigger: "axis" },
  grid: { left: 110, right: 30, top: 20, bottom: 24 },
  xAxis: {
    type: "value",
    splitLine: { lineStyle: { color: "#e5efec" } },
    axisLabel: { color: "#5f7774" }
  },
  yAxis: {
    type: "category",
    inverse: true,
    data: data.value?.topics.map((item) => item.topic) || [],
    axisLabel: { color: "#405b57" }
  },
  series: [
    {
      type: "bar",
      barWidth: 14,
      itemStyle: { color: "#14b8a6", borderRadius: [0, 8, 8, 0] },
      data: data.value?.topics.map((item) => item.count) || []
    }
  ]
}));

async function load() {
  // 请求感受度聚合数据；首次进入与右上角刷新走同一条路径。
  loading.value = true;
  try {
    data.value = await getSentiment();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载感受度失败");
  } finally {
    loading.value = false;
  }
}

usePageRefresh(() => props.moduleKey, load);
</script>

<template>
  <div v-loading="loading" class="page-stack">
    <div v-if="data" class="source-line">
      <el-tag :type="data.source === 'sample' ? 'warning' : 'success'" effect="plain">
        {{ data.source === "sample" ? "样例数据" : "真实对话聚合" }}
      </el-tag>
      <el-tag v-if="data.estimated" type="info" effect="plain">满意度为估算值</el-tag>
      <span>{{ data.period }} · 样本 {{ data.sample_size }} 轮</span>
    </div>

    <div v-if="data" class="sentiment-grid">
      <article class="sentiment-card positive">
        <span>正向</span>
        <strong>{{ Math.round(data.summary.positive * 100) }}%</strong>
        <small>历史兴趣、文化体验与服务认可</small>
      </article>
      <article class="sentiment-card neutral">
        <span>中性</span>
        <strong>{{ Math.round(data.summary.neutral * 100) }}%</strong>
        <small>信息询问与路线确认</small>
      </article>
      <article class="sentiment-card negative">
        <span>负向</span>
        <strong>{{ Math.round(data.summary.negative * 100) }}%</strong>
        <small>疲劳、排队、餐饮与信息不确定</small>
      </article>
      <article class="sentiment-card score">
        <span>满意度</span>
        <strong>{{ data.summary.satisfaction }}</strong>
        <small>无评分时按情感映射估算，需标注</small>
      </article>
    </div>

    <div v-if="data" class="content-grid">
      <el-card shadow="never" class="panel span-2">
        <template #header><h3>情感趋势</h3></template>
        <EChart :option="trendOption" height="290px" />
      </el-card>
      <el-card shadow="never" class="panel">
        <template #header><h3>关注点分布</h3></template>
        <EChart :option="topicOption" height="290px" />
      </el-card>
    </div>

    <div v-if="data" class="content-grid">
      <el-card shadow="never" class="panel">
        <template #header><h3>服务建议</h3></template>
        <div class="suggestion-list">
          <article v-for="(item, index) in data.suggestions" :key="item">
            <span>{{ index + 1 }}</span>
            <p>{{ item }}</p>
          </article>
        </div>
      </el-card>
      <el-card shadow="never" class="panel">
        <template #header><h3>代表性原话</h3></template>
        <blockquote
          v-for="item in data.representative_quotes"
          :key="item.text"
          :class="['quote', item.sentiment]"
        >
          {{ item.text }}
        </blockquote>
      </el-card>
    </div>
  </div>
</template>
