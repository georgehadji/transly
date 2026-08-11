// Document/segment/progress/dashboard response shapes shared between the web
// app and any other consumer. Plain interfaces, not zod schemas: these are
// first-party API responses already validated server-side by Pydantic, so a
// second runtime validation pass at the boundary buys nothing - only the type
// needs sharing.

export interface DocumentResponse {
  id: string;
  project_id: string;
  filename: string;
  status: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface QaFlag {
  agent: string;
  severity: "error" | "warning" | "info";
  message: string;
}

export interface QaFlags {
  flags: QaFlag[];
  has_errors?: boolean;
  has_warnings?: boolean;
}

export interface SegmentResponse {
  id: string;
  chapter_id: string;
  source_text: string;
  target_text: string | null;
  status: string;
  index: number;
  model_used: string | null;
  qa_flags: QaFlags | null;
}

export interface ProgressEvent {
  type: "connected" | "status" | "progress" | "error";
  status?: string;
  current?: number;
  total?: number;
  message?: string;
}

export interface DashboardResponse {
  project_id: string;
  total_segments: number;
  segments_by_status: Record<string, number>;
  total_cost_milli_cents: number;
  total_qa_cost_milli_cents: number;
  cost_by_model: Record<string, number>;
  qa_flags_by_severity: Record<string, number>;
  qa_flags_by_agent: Record<string, number>;
  model_performance: Record<string, Record<string, number>>;
  documents: Array<{
    id: string;
    filename: string;
    status: string;
    segment_count: number;
  }>;
  terminology_variance: Array<{
    source_term: string;
    target_term: string;
    total_segments: number;
    renderings: Record<string, number>;
  }>;
}
