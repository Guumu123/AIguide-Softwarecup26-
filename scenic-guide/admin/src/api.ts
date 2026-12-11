// 管理后台 HTTP 封装：统一处理 JSON 请求、错误信息和各业务接口地址。
import type {
  AvatarProfile,
  DashboardData,
  KnowledgeData,
  OverviewData,
  RouteAnalytics,
  SentimentData,
  TourismAttractions,
  TourismFilterQuery,
  TourismMeta,
  TourismOverview,
  TourismProfiles,
  TourismQuality,
  TourismSpending,
  TourismTrend
} from "./types";

export type AuditEntry = {
  id: number;
  username: string | null;
  action: string;
  target: string | null;
  detail: string | null;
  created_at: string;
};

// 桌面应用由 preload 注入后端绝对地址；浏览器调试时回退到 Vite 代理的相对路径。
const API_BASE = (globalThis as { __SCENIC_API_BASE__?: string }).__SCENIC_API_BASE__ || "";
const TOKEN_KEY = "scenic-admin-token";

let authToken = "";

export function apiUrl(path: string): string {
  return API_BASE + path;
}

export function setAuthToken(token: string): void {
  authToken = token || "";
  if (authToken) {
    sessionStorage.setItem(TOKEN_KEY, authToken);
  } else {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

export function restoreAuthToken(): string {
  if (!authToken) {
    authToken = sessionStorage.getItem(TOKEN_KEY) || "";
  }
  return authToken;
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...(extra || {}) };
  if (authToken) {
    headers.Authorization = `Bearer ${authToken}`;
  }
  return headers;
}

export async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(apiUrl(path), {
    ...init,
    headers: authHeaders(init.headers as Record<string, string> | undefined)
  });
  if (response.status === 401) {
    // 令牌失效时清空本地会话，App.vue 会退回登录页。
    setAuthToken("");
    if (typeof window !== "undefined") {
      window.dispatchEvent(new Event("scenic-auth-expired"));
    }
  }
  return response;
}

async function getJson<T>(path: string): Promise<T> {
  // 通用 GET 请求：后端错误优先读取 detail 字段。
  const response = await request(path);
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as {
      detail?: string;
    };
    throw new Error(body.detail || `请求失败（HTTP ${response.status}）`);
  }
  return (await response.json()) as T;
}

export function getOverview(): Promise<OverviewData> {
  // 数据总览：KPI、趋势、热门问题和最近对话。
  return getJson<OverviewData>("/api/admin/overview");
}

export function getKnowledge(): Promise<KnowledgeData> {
  // 知识库：Dify 绑定、本地/远程文档和 FAQ。
  return getJson<KnowledgeData>("/api/admin/knowledge");
}

export async function retrieveKnowledge(query: string, topK = 4) {
  // 知识库检索测试，响应中的 source 用于区分 Dify 和本地回退。
  const response = await request("/api/admin/knowledge/retrieve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, top_k: topK })
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "检索测试失败");
  }
  return body as {
    source: string;
    query: string;
    items: Array<{
      content: string;
      score?: number | null;
      source?: string | null;
    }>;
  };
}

export async function uploadKnowledge(file: File, docType = "景区资料") {
  // 以 multipart/form-data 上传文档，后端会同时写本地索引和 Dify。
  const form = new FormData();
  form.append("file", file);
  form.append("doc_type", docType);
  const response = await request("/api/admin/knowledge/upload", {
    method: "POST",
    body: form
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "上传文档失败");
  }
  return body as { source: string; message: string; warning?: string | null };
}

export async function deleteKnowledge(documentId: string) {
  // 删除文档时同时清理本地记录和 Dify 向量文档。
  const response = await request(
    `/api/admin/knowledge/documents/${encodeURIComponent(documentId)}`,
    { method: "DELETE" }
  );
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "删除文档失败");
  }
  return body as { source: string; deleted: string };
}

export type FaqInput = {
  question: string;
  answer: string;
  category: string;
  priority: number;
  enabled: boolean;
};

export async function saveFaq(faq: FaqInput, faqId?: string) {
  // 有 faqId 时更新，否则新增 FAQ。
  const response = await request(
    faqId
      ? `/api/admin/knowledge/faqs/${encodeURIComponent(faqId)}`
      : "/api/admin/knowledge/faqs",
    {
      method: faqId ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(faq)
    }
  );
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "保存 FAQ 失败");
  }
  return body as { source: string; faq: FaqInput & { id: string } };
}

export async function deleteFaq(faqId: string) {
  const response = await request(
    `/api/admin/knowledge/faqs/${encodeURIComponent(faqId)}`,
    { method: "DELETE" }
  );
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "删除 FAQ 失败");
  }
  return body as { source: string; deleted: string };
}

export async function getAvatar(): Promise<{
  source: string;
  profile: AvatarProfile;
}> {
  return getJson("/api/admin/avatar");
}

export async function saveAvatar(profile: AvatarProfile) {
  // 保存形象记录；实际 Live2D 皮套仍由 digital-human/conf.yaml 决定。
  const response = await request("/api/admin/avatar", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(profile)
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "保存形象配置失败");
  }
  return body as { message: string; profile: AvatarProfile };
}

export function getSentiment(): Promise<SentimentData> {
  // 游客感受度：情感比例、趋势、关注点和服务建议。
  return getJson<SentimentData>("/api/admin/sentiment");
}

export function getDashboard(): Promise<DashboardData> {
  // 数据大屏：实时 KPI、小时趋势、热门问题和健康指标。
  return getJson<DashboardData>("/api/admin/dashboard");
}

export async function getConversations() {
  // 最近对话轮次，用于落库证明和对话管理页。
  return getJson<{ source: string; total: number; items: import("./types").Conversation[] }>(
    "/api/admin/conversations"
  );
}

export async function writeAudit(action: string, target?: string, detail?: string) {
  // 管理端与桌面应用共用的审计写入入口。
  const response = await request("/api/admin/audit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, target: target ?? null, detail: detail ?? null })
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "写入审计日志失败");
  }
  return body as { ok: boolean };
}

export async function getAudit(limit = 50): Promise<{ items: AuditEntry[] }> {
  const response = await request(`/api/admin/audit?limit=${limit}`);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "读取审计日志失败");
  }
  return body as { items: AuditEntry[] };
}

export function getRouteAnalytics(): Promise<RouteAnalytics> {
  // 路线生成、采纳、完成、评分和兴趣分布。
  return getJson<RouteAnalytics>("/api/admin/routes/analytics");
}

function tourismQuery(query: TourismFilterQuery = {}) {
  // 只把非空筛选条件写入 URL，避免产生无意义参数。
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  });
  const suffix = params.toString();
  return suffix ? `?${suffix}` : "";
}

export function getTourismMeta(): Promise<TourismMeta> {
  // 游客分析筛选项和可用日期范围。
  return getJson<TourismMeta>("/api/admin/tourism/meta");
}

export function getTourismOverview(
  query: TourismFilterQuery = {}
): Promise<TourismOverview> {
  return getJson<TourismOverview>(
    `/api/admin/tourism/overview${tourismQuery(query)}`
  );
}

export function getTourismTrends(
  query: TourismFilterQuery = {},
  granularity: "day" | "month" = "month"
): Promise<TourismTrend> {
  const params = tourismQuery(query);
  const separator = params ? "&" : "?";
  return getJson<TourismTrend>(
    `/api/admin/tourism/trends${params}${separator}granularity=${granularity}`
  );
}

export function getTourismAttractions(
  query: TourismFilterQuery = {},
  limit = 50
): Promise<TourismAttractions> {
  const params = tourismQuery(query);
  const separator = params ? "&" : "?";
  return getJson<TourismAttractions>(
    `/api/admin/tourism/attractions${params}${separator}limit=${limit}`
  );
}

export function getTourismSpending(
  query: TourismFilterQuery = {}
): Promise<TourismSpending> {
  const params = tourismQuery(query);
  const separator = params ? "&" : "?";
  return getJson<TourismSpending>(
    `/api/admin/tourism/spending${params}${separator}group_by=overall`
  );
}

export function getTourismProfiles(
  query: TourismFilterQuery = {}
): Promise<TourismProfiles> {
  return getJson<TourismProfiles>(
    `/api/admin/tourism/profiles${tourismQuery(query)}`
  );
}

export function getTourismQuality(): Promise<TourismQuality> {
  return getJson<TourismQuality>("/api/admin/tourism/quality");
}
