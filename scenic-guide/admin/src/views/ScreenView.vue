<script setup lang="ts">
// 数据大屏：展示实时 KPI、小时服务趋势、热门问题和最近对话。
import type { EChartsOption } from "echarts";
import { ElMessage } from "element-plus";
import { computed, ref } from "vue";
import { getDashboard } from "../api";
import EChart from "../components/EChart.vue";
import { usePageRefresh } from "../refresh";
import type { DashboardData } from "../types";

const props = defineProps<{ moduleKey: string }>();

const data = ref<DashboardData>();
const loading = ref(true);

const hourlyOption = computed<EChartsOption>(() => ({
  // 小时趋势：柱状图表示服务人次，折线表示问答轮次。
  tooltip: { trigger: "axis" },
  legend: {
    top: 0,
    right: 10,
    textStyle: { color: "#5d6b76" }
  },
  grid: { left: 46, right: 28, top: 42, bottom: 28 },
  xAxis: {
    type: "category",
    data: data.value?.hourly.map((item) => item.hour) || [],
    axisLine: { lineStyle: { color: "#d5e7e2" } },
    axisLabel: { color: "#6b807d" }
  },
  yAxis: {
    type: "value",
    splitLine: { lineStyle: { color: "#e6f0ee" } },
    axisLabel: { color: "#6b807d" }
  },
  series: [
    {
      name: "服务人次",
      type: "bar",
      barWidth: 18,
      itemStyle: {
        color: "#0f766e",
        borderRadius: [6, 6, 0, 0]
      },
      data: data.value?.hourly.map((item) => item.service_count) || []
    },
    {
      name: "问答轮次",
      type: "line",
      smooth: true,
      symbolSize: 7,
      lineStyle: { color: "#d97706", width: 3 },
      itemStyle: { color: "#d97706" },
      data: data.value?.hourly.map((item) => item.turn_count) || []
    }
  ]
}));

async function load() {
  // 拉取大屏聚合数据；首次进入与右上角刷新走同一条路径。
  loading.value = true;
  try {
    data.value = await getDashboard();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载大屏失败");
  } finally {
    loading.value = false;
  }
}

usePageRefresh(() => props.moduleKey, load);
</script>

<template>
  <div v-loading="loading" class="screen-view">
    <div v-if="data" class="screen-head">
      <div>
        <p class="screen-eyebrow">LINGSHAN · REAL-TIME OPERATIONS</p>
        <h2>灵山胜境 AI 向导运营大屏</h2>
      </div>
      <div class="screen-head-right">
        <span class="live-dot" />
        <span>实时演示</span>
        <el-tag :type="data.source === 'sample' ? 'warning' : 'success'" effect="plain">
          {{ data.source === "sample" ? "样例数据" : "实时数据" }}
        </el-tag>
      </div>
    </div>

    <template v-if="data">
      <div class="screen-kpis">
        <article v-for="item in data.kpis" :key="item.key">
          <span>{{ item.label }}</span>
          <strong>{{ item.value }}</strong>
          <small>{{ item.unit }}</small>
        </article>
        <article>
          <span>知识命中率</span>
          <strong>{{ Math.round(data.health.kb_hit_rate * 100) }}%</strong>
          <small>检索并引用</small>
        </article>
      </div>

      <div class="screen-grid">
        <section class="screen-panel wide">
          <header>
            <h3>分时服务量</h3>
            <span>08:00–15:00</span>
          </header>
          <EChart :option="hourlyOption" height="330px" />
        </section>

        <section class="screen-panel">
          <header>
            <h3>热门问题</h3>
            <span>今日</span>
          </header>
          <ol class="screen-rank">
            <li v-for="(item, index) in data.hot_questions" :key="item.question">
              <span>{{ String(index + 1).padStart(2, "0") }}</span>
              <p>{{ item.question }}</p>
              <strong>{{ item.count }}</strong>
            </li>
          </ol>
        </section>

        <section class="screen-panel">
          <header>
            <h3>服务健康度</h3>
            <span>依赖与体验</span>
          </header>
          <div class="health-list">
            <div>
              <span>Qwen3-Omni</span>
              <el-tag :type="data.health.omni_configured ? 'success' : 'warning'">
                {{ data.health.omni_configured ? "已配置" : "未配置" }}
              </el-tag>
            </div>
            <div>
              <span>Dify 知识库</span>
              <el-tag :type="data.health.dify_configured ? 'success' : 'warning'">
                {{ data.health.dify_configured ? "已配置" : "未配置" }}
              </el-tag>
            </div>
            <div>
              <span>本地存储</span>
              <strong>SQLite · {{ data.health.local_documents ?? 0 }} 份文档</strong>
            </div>
            <div>
              <span>打断率</span>
              <strong>{{ (data.health.interrupt_rate * 100).toFixed(1) }}%</strong>
            </div>
            <div>
              <span>知识命中率</span>
              <strong>{{ (data.health.kb_hit_rate * 100).toFixed(0) }}%</strong>
            </div>
          </div>
        </section>

        <section class="screen-panel wide">
          <header>
            <h3>实时对话流</h3>
            <span>最新 3 轮</span>
          </header>
          <div class="live-list">
            <article
              v-for="item in data.recent_conversations"
              :key="item.session_id + item.time"
            >
              <div>
                <span>{{ item.time }}</span>
                <el-tag size="small" effect="plain">
                  {{ item.mode === "voice" ? "语音" : "文本" }}
                </el-tag>
              </div>
              <strong>{{ item.question }}</strong>
              <p>{{ item.answer }}</p>
            </article>
          </div>
        </section>
      </div>
    </template>
  </div>
</template>
