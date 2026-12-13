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

// 右上角「操作手册」：打开项目速览对话框，首次接触系统的人也能在一屏内看懂。
const manualOpen = ref(false);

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
          <el-button @click="manualOpen = true">操作手册</el-button>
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

    <el-dialog
      v-model="manualOpen"
      title="操作手册 · 项目速览"
      width="720px"
      align-center
      class="manual-dialog"
    >
      <div class="manual">
        <section>
          <h3>这个系统做什么</h3>
          <p>
            面向景区的导览数字人：游客问一句话，系统检索景区资料，用带形象和音色的数字人语音作答，
            回答连同引用与耗时一起落库，再由后台做运营分析。全部服务跑在本机，可离线演示。
          </p>
        </section>

        <section>
          <h3>一次问答经过哪几步</h3>
          <ol class="manual-steps">
            <li><b>入口</b>　数字人侧只认 OpenAI 兼容协议（<code>/v1</code>），后台走 <code>/api</code>。</li>
            <li><b>检索</b>　Dify 混合检索 + 显式 Rerank 优先；Dify 异常时自动回退 SQLite 关键词与 FAQ，来源如实返回。</li>
            <li><b>生成</b>　Qwen3-Omni 一次产出文字与原生语音，SSE 依次回传转写、引用、文本、音频。</li>
            <li><b>落库</b>　回答、引用与错误码写在同一个事务里。</li>
            <li><b>消费</b>　大屏、感受度、对话管理与路线效果读同一份 SQLite。</li>
          </ol>
        </section>

        <section>
          <h3>九个模块</h3>
          <p class="manual-tags">
            <span>数据总览</span><span>知识库管理</span><span>数字人形象</span>
            <span>游客感受度</span><span>数据大屏</span><span>运行控制</span>
            <span>对话管理</span><span>游客运营分析</span><span>路线效果</span>
          </p>
          <p class="manual-hint">P0 必选模块是知识库、形象、感受度、大屏与运行控制；P1 辅助分析是总览、对话、运营分析与路线效果。</p>
        </section>

        <section>
          <h3>实测口径</h3>
          <div class="manual-metrics">
            <div><strong>100 / 100</strong><span>事实问答准确率</span></div>
            <div><strong>3.93 / 4.89 s</strong><span>首音频 P50 / P95，30 次全部成功</span></div>
            <div><strong>10 / 10</strong><span>语音问答回归</span></div>
          </div>
        </section>

        <section>
          <h3>边界</h3>
          <ul class="manual-limits">
            <li>运行库是 SQLite；PostgreSQL 只有目标 DDL，仓储层尚未切换。</li>
            <li>语音是半双工：手动录音、转写、生成、播报，播报中可手动打断。</li>
            <li>数字人底座是 Open-LLM-VTuber 1.2.1（MIT）；自研部分是知识网关、Omni 适配、语音桥接、后台与游客分析。</li>
          </ul>
        </section>
      </div>

      <template #footer>
        <el-button type="primary" @click="manualOpen = false">知道了</el-button>
      </template>
    </el-dialog>
  </div>
</template>
