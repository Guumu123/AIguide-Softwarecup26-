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

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as {
      detail?: string;
    };
    throw new Error(body.detail || `请求失败（HTTP ${response.status}）`);
  }
  return (await response.json()) as T;
}

export function getOverview(): Promise<OverviewData> {
  return getJson<OverviewData>("/api/admin/overview");
}

export function getKnowledge(): Promise<KnowledgeData> {
  return getJson<KnowledgeData>("/api/admin/knowledge");
}

export async function retrieveKnowledge(query: string, topK = 4) {
  const response = await fetch("/api/admin/knowledge/retrieve", {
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
  const form = new FormData();
  form.append("file", file);
  form.append("doc_type", docType);
  const response = await fetch("/api/admin/knowledge/upload", {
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
  const response = await fetch(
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
  const response = await fetch(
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
  const response = await fetch(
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
  const response = await fetch("/api/admin/avatar", {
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
  return getJson<SentimentData>("/api/admin/sentiment");
}

export function getDashboard(): Promise<DashboardData> {
  return getJson<DashboardData>("/api/admin/dashboard");
}

export async function getConversations() {
  return getJson<{ source: string; total: number; items: import("./types").Conversation[] }>(
    "/api/admin/conversations"
  );
}

export function getRouteAnalytics(): Promise<RouteAnalytics> {
  return getJson<RouteAnalytics>("/api/admin/routes/analytics");
}

function tourismQuery(query: TourismFilterQuery = {}) {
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
