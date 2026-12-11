// 管理员会话：账号密码校验、令牌保存与登录态失效处理。
import { ref } from "vue";
import { apiUrl, request, restoreAuthToken, setAuthToken } from "./api";

export type AdminInfo = { username: string; role: string };

const admin = ref<AdminInfo | null>(null);
const initialized = ref<boolean | null>(null);
const busy = ref(false);
const error = ref("");

export function useAdminSession() {
  return { admin, initialized, busy, error };
}

export async function loadAuthStatus(): Promise<void> {
  const response = await fetch(apiUrl("/api/admin/auth/status"));
  if (!response.ok) {
    throw new Error("无法读取鉴权状态，请确认知识网关已启动");
  }
  const body = await response.json();
  initialized.value = Boolean(body.initialized);
}

// 知识网关可能在应用启动后才就绪，这里轮询等待，避免首屏直接报"无法连接"。
export async function loadAuthStatusWithRetry(
  attempts = 40,
  delayMs = 500
): Promise<void> {
  let lastError: unknown = new Error("无法连接知识网关");
  for (let index = 0; index < attempts; index += 1) {
    try {
      await loadAuthStatus();
      return;
    } catch (reason) {
      lastError = reason;
      await new Promise((resolve) => setTimeout(resolve, delayMs));
    }
  }
  throw lastError instanceof Error ? lastError : new Error(String(lastError));
}

export async function initAdmin(username: string, password: string): Promise<void> {
  const response = await request("/api/admin/auth/init", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password })
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "创建管理员账号失败");
  }
  initialized.value = true;
}

export async function login(username: string, password: string): Promise<void> {
  const response = await request("/api/admin/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password })
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "登录失败");
  }
  setAuthToken(body.token);
  admin.value = { username: body.username, role: body.role };
}

export async function logout(): Promise<void> {
  try {
    await request("/api/admin/logout", { method: "POST" });
  } catch (reason) {
    // 注销失败也要清空本地会话，避免卡在已登录状态。
  }
  setAuthToken("");
  admin.value = null;
}

export async function restoreSession(): Promise<void> {
  const token = restoreAuthToken();
  if (!token) {
    return;
  }
  const response = await request("/api/admin/me");
  if (!response.ok) {
    setAuthToken("");
    return;
  }
  admin.value = await response.json();
}

export function clearSession(): void {
  setAuthToken("");
  admin.value = null;
}
