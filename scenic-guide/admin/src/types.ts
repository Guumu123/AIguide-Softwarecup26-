export type Kpi = {
  key: string;
  label: string;
  value: number;
  unit: string;
  delta: number;
  delta_label?: string;
};

export type TrendPoint = {
  date: string;
  service_count: number;
  turn_count: number;
  satisfaction: number;
};

export type HotQuestion = {
  question: string;
  count: number;
};

export type Conversation = {
  time: string;
  session_id: string;
  question: string;
  answer: string;
  mode: "voice" | "text";
  emotion: "positive" | "neutral" | "negative";
  first_audio_ms: number | null;
  interrupted: boolean;
};

export type OverviewData = {
  source: string;
  generated_at: string;
  kpis: Kpi[];
  trend: TrendPoint[];
  hot_questions: HotQuestion[];
  recent_conversations: Conversation[];
};

export type KnowledgeDocument = {
  id: string;
  filename: string;
  doc_type: string;
  status: string;
  chunk_count: number;
  updated_at: string;
};

export type KnowledgeData = {
  source: string;
  generated_at: string;
  warning?: string | null;
  scenic_area: string;
  binding: {
    provider: string;
    dataset_id: string;
    dataset_name: string;
    configured: boolean;
    local_documents?: number;
    local_mode?: boolean;
  };
  documents: KnowledgeDocument[];
  faqs: Array<{
    id: string;
    question: string;
    answer?: string;
    category: string;
    hits: number;
    priority?: number;
    enabled?: boolean;
    updated_at?: string;
  }>;
};

export type AvatarProfile = {
  name: string;
  skin_id: string;
  model_url: string;
  preview_url: string | null;
  voice_id: string;
  voice_speed: number;
  speech_style: string;
  ui_theme: string;
  license_note: string;
  published: boolean;
};

export type SentimentData = {
  source: string;
  generated_at: string;
  period: string;
  sample_size: number;
  estimated: boolean;
  summary: {
    positive: number;
    neutral: number;
    negative: number;
    satisfaction: number;
  };
  trend: Array<{
    date: string;
    positive: number;
    neutral: number;
    negative: number;
  }>;
  topics: Array<{
    topic: string;
    count: number;
    sentiment: string;
  }>;
  suggestions: string[];
  representative_quotes: Array<{
    sentiment: string;
    text: string;
  }>;
};

export type DashboardData = {
  source: string;
  generated_at: string;
  kpis: Kpi[];
  hourly: Array<{
    hour: string;
    service_count: number;
    turn_count: number;
  }>;
  hot_questions: HotQuestion[];
  recent_conversations: Conversation[];
  health: {
    omni_configured: boolean;
    dify_configured: boolean;
    storage?: string;
    local_documents?: number;
    interrupt_rate: number;
    kb_hit_rate: number;
  };
};

export type RouteAnalytics = {
  source: string;
  summary: {
    generated: number;
    adopted: number;
    completed: number;
    average_rating: number | null;
  };
  interests: Array<{ name: string; share: number }>;
};

export type TourismEnvelope = {
  source: "tourism_sample_db";
  is_sample: true;
  data_basis: "historical_sample";
  generated_at: string;
  data_period: string | null;
  batch_id?: string;
  raw_row_count?: number;
  fact_row_count?: number;
  record_count: number;
  tourist_count: number;
  warning?: string | null;
};

export type TourismFilterQuery = {
  date_from?: string;
  date_to?: string;
  attraction_id?: string;
  attraction_type?: string;
  age_band?: string;
  gender?: string;
  group_size?: number;
};

export type TourismMeta = TourismEnvelope & {
  attractions: Array<{
    attraction_id: string;
    attraction_name: string;
    attraction_type: string;
    record_count: number;
    type_conflict: boolean;
  }>;
  attraction_types: string[];
  age_bands: string[];
  genders: string[];
  group_sizes: number[];
  age_range: { min: number; max: number };
  satisfaction_range: { min: number; max: number };
  group_size_range: { min: number; max: number };
};

export type TourismOverview = TourismEnvelope & {
  avg_satisfaction: number | null;
  avg_total_cost: number | null;
  avg_stay_duration: number | null;
  free_ticket_rate: number | null;
  low_satisfaction_rate: number | null;
};

export type TourismTrend = TourismEnvelope & {
  granularity: "day" | "month";
  points: Array<{
    period: string;
    record_count: number;
    tourist_count: number;
    avg_satisfaction: number | null;
    avg_total_cost: number | null;
    avg_stay_duration: number | null;
  }>;
};

export type TourismAttraction = {
  attraction_id: string;
  attraction_name: string;
  canonical_type: string;
  type_conflict: boolean;
  record_count: number;
  tourist_count: number;
  sample_share: number | null;
  avg_satisfaction: number | null;
  low_satisfaction_rate: number | null;
  avg_stay_duration: number | null;
  avg_total_cost: number | null;
  free_ticket_rate: number | null;
  secondary_spend_ratio: number | null;
  sample_sufficient: boolean;
};

export type TourismAttractions = TourismEnvelope & {
  items: TourismAttraction[];
  total: number;
  limit: number;
  offset: number;
  sample_sufficient: boolean;
  page_record_count: number;
};

export type TourismSpendingComponent = {
  key: string;
  label: string;
  amount: number;
  share: number | null;
};

export type TourismSpending = TourismEnvelope & {
  group_by: "overall" | "attraction_type" | "age_band";
  items: Array<{
    scope_key: string;
    record_count: number;
    total_spend: number;
    components: TourismSpendingComponent[];
  }>;
};

export type TourismSegment = {
  segment: string;
  record_count: number;
  tourist_count: number;
  avg_satisfaction: number | null;
  avg_total_cost: number | null;
  avg_stay_duration: number | null;
};

export type TourismProfiles = TourismEnvelope & {
  blocks: {
    age_band: TourismSegment[];
    gender: TourismSegment[];
    group_size: TourismSegment[];
  };
};

export type TourismQuality = TourismEnvelope & {
  status: string;
  elapsed: {
    started_at: string | null;
    finished_at: string | null;
  };
  counts: {
    raw_row_count: number;
    fact_row_count: number;
    tourist_count: number;
    attraction_count: number;
    variants: number;
    unique_contents: number;
    duplicate_key_rows: number;
    duplicate_key_groups: number;
    type_conflicts: number;
    warning_count: number;
  };
  checks: Array<{
    check_id: string;
    category: string;
    severity: "critical" | "warning" | "info";
    title: string;
    expected: string | null;
    actual: string | null;
    passed: boolean;
    detail: Record<string, unknown>;
  }>;
  type_conflicts: Array<{
    attraction_id: string;
    attraction_name: string;
    canonical_type: string;
    candidates: Array<{ type: string; count: number }>;
  }>;
};
