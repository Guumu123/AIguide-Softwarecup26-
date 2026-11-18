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
