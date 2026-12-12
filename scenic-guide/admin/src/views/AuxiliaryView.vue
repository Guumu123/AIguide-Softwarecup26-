<script setup lang="ts">
// 辅助分析页：复用同一组件展示对话管理、感受度摘要或路线效果。
import type { EChartsOption } from "echarts";
import { ElMessage } from "element-plus";
import { computed, ref } from "vue";
import {
  getConversations,
  getRouteAnalytics,
  getSentiment
} from "../api";
import EChart from "../components/EChart.vue";
import { usePageRefresh } from "../refresh";
import type {
  Conversation,
  RouteAnalytics,
  SentimentData
} from "../types";

const props = defineProps<{
  mode: "conversation" | "insight" | "route";
  moduleKey: string;
}>();

const loading = ref(true);
const conversations = ref<Conversation[]>([]);
const sentiment = ref<SentimentData>();
const routes = ref<RouteAnalytics>();
const source = ref("sample");

const routeOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: "item" },
  legend: { bottom: 0 },
  series: [
    {
      type: "pie",
      radius: ["48%", "72%"],
      center: ["50%", "45%"],
      label: { formatter: "{b}\n{d}%" },
      data:
        routes.value?.interests.map((item) => ({
          name: item.name,
          value: Math.round(item.share * 100)
        })) || []
    }
  ]
}));

async function load() {
  // 根据 mode 加载不同数据源，避免为三个辅助页面重复创建组件。
  loading.value = true;
  try {
    if (props.mode === "conversation") {
      // 对话管理：最近轮次、引用、打断和延迟。
      const response = await getConversations();
      conversations.value = response.items;
      source.value = response.source;
    } else if (props.mode === "insight") {
      // 游客洞察摘要：与感受度页共用同一聚合接口。
      sentiment.value = await getSentiment();
      source.value = sentiment.value.source;
    } else {
      // 路线效果：生成、采纳、完成、评分和兴趣分布。
      routes.value = await getRouteAnalytics();
      source.value = routes.value.source;
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载失败");
  } finally {
    loading.value = false;
  }
}

// mode 与 moduleKey 同步变化，换页重新取数由刷新通道统一处理。
usePageRefresh(() => props.moduleKey, load);
</script>

<template>
  <div v-loading="loading" class="page-stack">
    <div class="source-line">
      <el-tag :type="source === 'sample' ? 'warning' : 'success'" effect="plain">
        {{ source === "sample" ? "样例数据" : "本地实时数据" }}
      </el-tag>
      <span v-if="source === 'sample'">辅助分析页，当前使用演示数据。</span>
      <span v-else>数据来自本地持久化的真实运行记录。</span>
    </div>

    <template v-if="mode === 'conversation'">
      <el-card shadow="never" class="panel">
        <template #header><h3>对话轮次</h3></template>
        <el-table :data="conversations">
          <el-table-column prop="time" label="时间" width="100" />
          <el-table-column prop="session_id" label="会话" width="140" />
          <el-table-column prop="question" label="问题" min-width="260" />
          <el-table-column prop="answer" label="回答" min-width="320" />
          <el-table-column prop="mode" label="输入" width="80" />
          <el-table-column prop="first_audio_ms" label="首音频" width="100">
            <template #default="{ row }">
              {{ row.first_audio_ms ? `${row.first_audio_ms} ms` : "—" }}
            </template>
          </el-table-column>
          <el-table-column prop="interrupted" label="打断" width="80">
            <template #default="{ row }">{{ row.interrupted ? "是" : "否" }}</template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>

    <template v-else-if="mode === 'insight' && sentiment">
      <div class="metric-grid three">
        <article class="metric-card">
          <div class="metric-label">样本量</div>
          <div class="metric-value">{{ sentiment.sample_size }}<small>轮</small></div>
        </article>
        <article class="metric-card">
          <div class="metric-label">主要关注点</div>
          <div class="metric-value compact">{{ sentiment.topics[0]?.topic }}</div>
        </article>
        <article class="metric-card">
          <div class="metric-label">满意度</div>
          <div class="metric-value">{{ sentiment.summary.satisfaction }}<small>/5</small></div>
        </article>
      </div>
      <el-card shadow="never" class="panel">
        <template #header><h3>关注点与情绪</h3></template>
        <el-table :data="sentiment.topics">
          <el-table-column prop="topic" label="关注点" min-width="220" />
          <el-table-column prop="count" label="提及次数" width="120" />
          <el-table-column prop="sentiment" label="主要情绪" width="120" />
          <el-table-column label="占比" min-width="260">
            <template #default="{ row }">
              <el-progress
                :percentage="Math.round((row.count / sentiment!.sample_size) * 100)"
              />
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </template>

    <template v-else-if="mode === 'route' && routes">
      <div class="metric-grid">
        <article class="metric-card">
          <div class="metric-label">路线生成</div>
          <div class="metric-value">{{ routes.summary.generated }}<small>次</small></div>
        </article>
        <article class="metric-card">
          <div class="metric-label">采纳率</div>
          <div class="metric-value">
            {{ routes.summary.generated ? Math.round((routes.summary.adopted / routes.summary.generated) * 100) : 0 }}<small>%</small>
          </div>
        </article>
        <article class="metric-card">
          <div class="metric-label">完成率</div>
          <div class="metric-value">
            {{ routes.summary.adopted ? Math.round((routes.summary.completed / routes.summary.adopted) * 100) : 0 }}<small>%</small>
          </div>
        </article>
        <article class="metric-card">
          <div class="metric-label">平均评分</div>
          <div class="metric-value">{{ routes.summary.average_rating ?? "暂无" }}<small>/5</small></div>
        </article>
      </div>
      <div class="content-grid">
        <el-card shadow="never" class="panel span-2">
          <template #header><h3>兴趣分布</h3></template>
          <EChart :option="routeOption" height="340px" />
        </el-card>
        <el-card shadow="never" class="panel">
          <template #header><h3>路线指标</h3></template>
          <div class="health-list light">
            <div><span>生成</span><strong>{{ routes.summary.generated }}</strong></div>
            <div><span>采纳</span><strong>{{ routes.summary.adopted }}</strong></div>
            <div><span>完成</span><strong>{{ routes.summary.completed }}</strong></div>
            <div><span>评分</span><strong>{{ routes.summary.average_rating ?? "暂无" }}</strong></div>
          </div>
        </el-card>
      </div>
    </template>
  </div>
</template>
