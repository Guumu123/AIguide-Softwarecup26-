<template>
  <div class="runtime-view">
    <div class="metric-grid three">
      <article class="metric-card">
        <div class="metric-label">运行中的服务</div>
        <div class="metric-value">{{ runningCount }}<small>/ {{ services.length }}</small></div>
      </article>
      <article class="metric-card">
        <div class="metric-label">审计记录</div>
        <div class="metric-value">{{ audits.length }}<small>条</small></div>
      </article>
      <article class="metric-card">
        <div class="metric-label">桌面应用</div>
        <div class="metric-value compact">{{ desktopMode ? "已启用" : "浏览器模式" }}</div>
      </article>
    </div>

    <el-card shadow="never" class="panel">
      <template #header>
        <div class="card-head">
          <h3>服务运行控制</h3>
          <el-button size="small" @click="refresh">刷新状态</el-button>
        </div>
      </template>
      <div class="service-list">
        <article v-for="item in services" :key="item.key" class="service-row">
          <div class="service-main">
            <strong>{{ item.name }}</strong>
            <span class="service-desc">{{ item.desc }} · 127.0.0.1:{{ item.port }}</span>
          </div>
          <el-tag :type="item.running ? 'success' : 'info'" effect="plain">
            {{ item.running ? "运行中" : "未运行" }}
          </el-tag>
          <el-button v-if="!item.running" size="small" type="primary" :loading="busy === item.key" @click="start(item.key)">
            启动
          </el-button>
          <el-button v-else size="small" :loading="busy === item.key" @click="stop(item.key)">停止</el-button>
        </article>
      </div>
      <div class="runtime-actions">
        <el-button type="primary" :loading="busy === 'avatar-open'" @click="openDigitalHuman">
          启动数字人页面（系统 Edge）
        </el-button>
        <el-button :loading="busy === 'all'" @click="startAll">启动全部服务</el-button>
        <el-button @click="stopAll">停止全部服务</el-button>
      </div>
      <el-alert v-if="message" :title="message" type="info" show-icon :closable="true" class="runtime-alert" />
    </el-card>

    <el-card shadow="never" class="panel">
      <template #header><h3>管理端审计日志</h3></template>
      <el-table :data="audits" empty-text="暂无审计记录">
        <el-table-column prop="created_at" label="时间" width="180">
          <template #default="scope">{{ formatTime(scope.row.created_at) }}</template>
        </el-table-column>
        <el-table-column prop="username" label="账号" width="140" />
        <el-table-column prop="action" label="操作" width="200" />
        <el-table-column prop="target" label="对象" width="180" />
        <el-table-column prop="detail" label="说明" />
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
// 运行控制页：承接原桌面控制台的服务启停能力，并提供数字人启动入口。
import { computed, onMounted, onUnmounted, ref } from "vue";
import { getAudit, writeAudit } from "../api";
import { markRefreshed, usePageRefresh } from "../refresh";

const props = defineProps<{ moduleKey: string }>();

type ServiceItem = {
  key: string;
  name: string;
  port: number;
  desc: string;
  running: boolean;
};

type AuditItem = {
  id: number;
  username: string | null;
  action: string;
  target: string | null;
  detail: string | null;
  created_at: string;
};

const desktop = (globalThis as { scenicDesktop?: any }).scenicDesktop;
const desktopMode = computed(() => Boolean(desktop?.isDesktop));
const services = ref<ServiceItem[]>([]);
const audits = ref<AuditItem[]>([]);
const message = ref("");
const busy = ref("");

let timer = 0;

const runningCount = computed(() => services.value.filter((item) => item.running).length);

// 后端返回的是带时区的 ISO 时间，这里去掉 T 和时区后缀，避免表格换行。
function formatTime(value: string): string {
  if (!value) return "";
  return value.replace("T", " ").replace(/\+00:00$/, "");
}

async function refresh() {
  if (desktop?.servicesStatus) {
    services.value = await desktop.servicesStatus();
  }
  try {
    const body = await getAudit(50);
    audits.value = (body.items || []) as AuditItem[];
  } catch (reason) {
    // 刚停掉知识网关时审计接口也会失联，不能用这个错误盖掉操作结果提示。
    if (!message.value) {
      message.value = reason instanceof Error ? reason.message : String(reason);
    }
  }
}

async function start(key: string) {
  busy.value = key;
  message.value = "";
  try {
    const result = desktop?.servicesStart ? await desktop.servicesStart(key) : { ok: false, message: "浏览器模式下无法启停服务" };
    message.value = result.message;
    if (result.ok) {
      await writeAudit("service_start", key, result.message);
    }
  } finally {
    busy.value = "";
    await refresh();
  }
}

async function stop(key: string) {
  busy.value = key;
  message.value = "";
  try {
    // 知识网关承载着审计接口，停掉它之后这条停用记录就无处可写了，
    // 因此这类服务必须先落审计再停；其余服务停完再写即可。
    if (key === "backend") {
      await writeAudit("service_stop", key, "停止知识网关");
    }
    const result = desktop?.servicesStop ? await desktop.servicesStop(key) : { ok: false, message: "浏览器模式下无法启停服务" };
    message.value = result.message;
    if (result.ok && key !== "backend") {
      await writeAudit("service_stop", key, result.message);
    }
  } finally {
    busy.value = "";
    await refresh();
  }
}

async function startAll() {
  for (const item of services.value) {
    if (!item.running) {
      await start(item.key);
    }
  }
}

async function stopAll() {
  for (const item of services.value) {
    if (item.running) {
      await stop(item.key);
    }
  }
}

async function openDigitalHuman() {
  busy.value = "avatar-open";
  message.value = "";
  try {
    const url = "http://127.0.0.1:12393";
    if (desktop?.openEdge) {
      const result = await desktop.openEdge(url);
      message.value = result.message;
    } else {
      window.open(url, "_blank");
      message.value = "已在浏览器打开数字人页面：" + url;
    }
    await writeAudit("start_digital_human", "avatar:12393", "从运行控制页启动数字人页面");
  } finally {
    busy.value = "";
  }
}

usePageRefresh(() => props.moduleKey, refresh);

onMounted(() => {
  // 每 5 秒轮询一次服务状态，并把最后加载时间同步到「上次刷新」。
  timer = window.setInterval(() => {
    void refresh()
      .then(() => markRefreshed(props.moduleKey))
      .catch(() => undefined);
  }, 5000);
});

onUnmounted(() => {
  if (timer) {
    window.clearInterval(timer);
  }
});
</script>

<style scoped>
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.service-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.service-row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 14px;
  border: 1px solid #e3e9ef;
  border-radius: 10px;
  background: #f9fbfc;
}

.service-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.service-desc {
  font-size: 12px;
  color: #7b8894;
}

.runtime-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 16px;
}

.runtime-alert {
  margin-top: 14px;
}
</style>
