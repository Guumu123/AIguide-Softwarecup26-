<template>
  <div class="login-shell">
    <section class="login-card">
      <p class="eyebrow">SCENIC GUIDE · ADMIN CONSOLE</p>
      <h1>景区导览数字人后台</h1>
      <p class="login-desc">
        本机管理员专属的运营看板。{{ needsInit ? "首次运行，请先创建管理员账号。" : "请使用管理员账号登录。" }}
      </p>
      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="管理员账号">
          <el-input v-model="username" placeholder="至少 3 个字符" autocomplete="username" />
        </el-form-item>
        <el-form-item label="登录密码">
          <el-input
            v-model="password"
            type="password"
            show-password
            placeholder="至少 8 个字符"
            autocomplete="current-password"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-alert
          v-if="connecting"
          title="正在连接知识网关，首次启动可能需要几秒"
          type="info"
          show-icon
          :closable="false"
          class="login-alert"
        />
        <el-alert v-else-if="error" :title="error" type="error" show-icon :closable="false" class="login-alert" />
        <el-button
          type="primary"
          class="login-submit"
          :loading="busy"
          :disabled="!ready || connecting"
          @click="submit"
        >
          {{ needsInit ? "创建管理员账号" : "登录" }}
        </el-button>
        <el-button v-if="!connecting && error" class="login-retry" @click="reconnect">
          重新连接知识网关
        </el-button>
      </el-form>
      <p class="login-tip">
        密码使用加盐哈希保存，登录令牌只存在本机内存与当前窗口会话中，关闭应用即失效。
      </p>
    </section>
  </div>
</template>

<script setup lang="ts">
// 登录与首次初始化界面：未登录时整个后台不可见。
import { computed, onMounted, ref } from "vue";
import { initAdmin, loadAuthStatusWithRetry, login, useAdminSession } from "../auth";

const { initialized, busy, error } = useAdminSession();
const username = ref("");
const password = ref("");
const ready = ref(false);
const connecting = ref(true);

const needsInit = computed(() => initialized.value === false);

onMounted(async () => {
  await reconnect();
});

// 连接知识网关并读取鉴权状态：首次启动时网关由桌面应用自动拉起，可能需要几秒。
async function reconnect() {
  connecting.value = true;
  error.value = "";
  try {
    await loadAuthStatusWithRetry();
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : String(reason);
  } finally {
    connecting.value = false;
    ready.value = true;
  }
}

async function submit() {
  error.value = "";
  if (username.value.trim().length < 3) {
    error.value = "账号至少 3 个字符";
    return;
  }
  if (password.value.length < 8) {
    error.value = "密码至少 8 个字符";
    return;
  }
  busy.value = true;
  try {
    if (needsInit.value) {
      await initAdmin(username.value.trim(), password.value);
    }
    await login(username.value.trim(), password.value);
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : String(reason);
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
.login-shell {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(140deg, #16324a 0%, #1c4d6b 45%, #2b6f86 100%);
  padding: 32px;
}

.login-card {
  width: 420px;
  max-width: 100%;
  background: #ffffff;
  border-radius: 14px;
  padding: 34px 34px 26px;
  box-shadow: 0 18px 48px rgba(9, 30, 45, 0.28);
}

.eyebrow {
  margin: 0 0 6px;
  font-size: 12px;
  letter-spacing: 0.18em;
  color: #6d7c88;
}

.login-card h1 {
  margin: 0 0 10px;
  font-size: 26px;
  color: #16324a;
}

.login-desc {
  margin: 0 0 20px;
  font-size: 13px;
  line-height: 1.7;
  color: #5d6b76;
}

.login-alert {
  margin-bottom: 14px;
}

.login-submit {
  width: 100%;
  font-weight: 600;
}

.login-retry {
  width: 100%;
  margin-top: 10px;
}

.login-tip {
  margin: 18px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: #8794a0;
}
</style>
