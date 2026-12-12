<script setup lang="ts">
// 管理后台入口：集中定义页面模块、侧边栏分组和当前激活页面。
import { computed, onMounted, onUnmounted, ref } from "vue";
import AuxiliaryView from "./views/AuxiliaryView.vue";
import AvatarView from "./views/AvatarView.vue";
import KnowledgeView from "./views/KnowledgeView.vue";
import LoginView from "./views/LoginView.vue";
import OverviewView from "./views/OverviewView.vue";
import RuntimeView from "./views/RuntimeView.vue";
import ScreenView from "./views/ScreenView.vue";
import SentimentView from "./views/SentimentView.vue";
import TourismAnalysisView from "./views/TourismAnalysisView.vue";
import { loadAuthStatus, logout, restoreSession, useAdminSession } from "./auth";
import {
  formatRefreshTime,
  pageRefreshState,
  triggerRefresh
} from "./refresh";

type Module = {
  key: string;
  title: string;
  detail: string;
  status: "P0" | "P1";
  group: "必选模块" | "辅助分析";
};

// 必选模块覆盖知识库、形象、感受度和数据大屏；辅助分析用于对话、游客和路线。
const modules: Module[] = [
  {
    key: "overview",
    title: "数据总览",
    detail: "关键指标、服务趋势与最近对话",
    status: "P1",
    group: "辅助分析"
  },
  {
    key: "knowledge",
    title: "知识库管理",
    detail: "Dify 绑定、文档状态、FAQ 与检索测试",
    status: "P0",
    group: "必选模块"
  },
  {
    key: "avatar",
    title: "数字人形象",
    detail: "Live2D 皮套、Qwen3-Omni 音色与讲解风格",
    status: "P0",
    group: "必选模块"
  },
  {
    key: "sentiment",
    title: "游客感受度",
    detail: "关注点、情感趋势与现场服务建议",
    status: "P0",
    group: "必选模块"
  },
  {
    key: "screen",
    title: "数据大屏",
    detail: "服务人次、热门问题、满意度与实时对话",
    status: "P0",
    group: "必选模块"
  },
  {
    key: "conversation",
    title: "对话管理",
    detail: "轮次检索、引用、打断和延迟",
    status: "P1",
    group: "辅助分析"
  },
  {
    key: "tourism",
    title: "游客运营分析",
    detail: "历史客流、消费、景点与客群洞察",
    status: "P1",
    group: "辅助分析"
  },
  {
    key: "route",
    title: "路线效果",
    detail: "生成、采纳、完成和评分",
    status: "P1",
    group: "辅助分析"
  }
];

// 运行控制承接原桌面控制台的服务启停能力，属于必选模块。
modules.push({
  key: "runtime",
  title: "运行控制",
  detail: "服务启停、数字人启动与审计日志",
  status: "P0",
  group: "必选模块"
});

// 预先为每个模块建立刷新状态，避免渲染时再往响应式对象里补写键。
modules.forEach((item) => pageRefreshState(item.key));

// 当前页面 key；模板根据它切换到对应 Vue 视图。
const activeKey = ref("overview");
const active = computed(
  () => modules.find((item) => item.key === activeKey.value) ?? modules[0]
);
const p0 = modules.filter((item) => item.group === "必选模块");
const p1 = modules.filter((item) => item.group === "辅助分析");

// 管理员会话：未登录时只显示登录界面，看板数据一概不取。
const { admin } = useAdminSession();

function onAuthExpired() {
  admin.value = null;
}

onMounted(async () => {
  window.addEventListener("scenic-auth-expired", onAuthExpired);
  try {
    await loadAuthStatus();
    await restoreSession();
  } catch (reason) {
    console.warn("鉴权状态读取失败", reason);
  }
});

onUnmounted(() => {
  window.removeEventListener("scenic-auth-expired", onAuthExpired);
});

async function signOut() {
  await logout();
}

// 右上角刷新按钮：只刷新当前页面的数据，并显示该页上次刷新的时间。
const activeRefresh = computed(() => pageRefreshState(activeKey.value));
const lastRefreshText = computed(() => formatRefreshTime(activeRefresh.value.at));
const refreshing = computed(() => activeRefresh.value.pending);

function refreshNow() {
  triggerRefresh(activeKey.value);
}
</script>

<template>
  <LoginView v-if="!admin" />
  <div v-else class="admin-shell">
    <aside class="sidebar">
      <div class="brand">
        <span>AI GUIDE · ADMIN</span>
        <h1>景区导览数字人后台</h1>
      </div>

      <nav>
        <p class="nav-label">必选模块</p>
        <button
          v-for="module in p0"
          :key="module.key"
          :class="{ active: module.key === activeKey }"
          @click="activeKey = module.key"
        >
          <span>{{ module.title }}</span>
          <small>{{ module.status }}</small>
        </button>
        <p class="nav-label second">辅助分析</p>
        <button
          v-for="module in p1"
          :key="module.key"
          :class="{ active: module.key === activeKey }"
          @click="activeKey = module.key"
        >
          <span>{{ module.title }}</span>
          <small>{{ module.status }}</small>
        </button>
      </nav>

      <div class="sidebar-foot">
        <span class="health-dot" />
        <div>
          <strong>Open-LLM-VTuber 底座</strong>
          <small>Qwen3-Omni · Dify · SQLite</small>
        </div>
      </div>
    </aside>

    <main class="workspace">
      <header class="workspace-head">
        <div>
          <p class="eyebrow">ADMIN CONSOLE / {{ active.status }}</p>
          <h2>{{ active.title }}</h2>
          <p>{{ active.detail }}</p>
        </div>
        <div class="head-actions">
          <el-button :loading="refreshing" @click="refreshNow">刷新</el-button>
          <span class="refresh-hint">上次刷新 {{ lastRefreshText }}</span>
          <el-tag type="warning" effect="plain">演示环境</el-tag>
          <el-tag effect="plain">{{ admin.username }}</el-tag>
          <el-button>操作手册</el-button>
          <el-button @click="signOut">退出登录</el-button>
        </div>
      </header>

      <RuntimeView v-if="activeKey === 'runtime'" :module-key="activeKey" />
      <OverviewView v-else-if="activeKey === 'overview'" :module-key="activeKey" />
      <KnowledgeView v-else-if="activeKey === 'knowledge'" :module-key="activeKey" />
      <AvatarView v-else-if="activeKey === 'avatar'" :module-key="activeKey" />
      <SentimentView v-else-if="activeKey === 'sentiment'" :module-key="activeKey" />
      <ScreenView v-else-if="activeKey === 'screen'" :module-key="activeKey" />
      <TourismAnalysisView v-else-if="activeKey === 'tourism'" :module-key="activeKey" />
      <AuxiliaryView
        v-else
        :module-key="activeKey"
        :mode="
          activeKey === 'conversation'
            ? 'conversation'
            : 'route'
        "
      />
    </main>
  </div>
</template>
