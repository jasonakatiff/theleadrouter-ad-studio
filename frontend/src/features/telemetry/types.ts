import type { PaginatedResponse, PaginationMeta } from '@adstudio/contracts';

export type TelemetryLevel = 'info' | 'warning' | 'error';

export type TelemetryKind =
  | 'request'
  | 'exception'
  | 'dependency'
  | 'database'
  | 'job'
  | 'operation'
  | 'browser'
  | 'feedback'
  | 'audit'
  | 'lifecycle'
  | 'log';

export interface TelemetryEventRecord {
  id: string;
  created_at: string;
  trace_id: string;
  span_id: string;
  parent_span_id: string | null;
  request_id: string | null;
  session_id: string | null;
  user_id: string | null;
  kind: TelemetryKind | string;
  level: TelemetryLevel;
  name: string;
  message: string | null;
  duration_ms: number | null;
  status_code: number | null;
  fingerprint: string | null;
  attributes: Record<string, unknown>;
  environment: string;
  release: string | null;
}

export interface TelemetryTraceResponse extends PaginatedResponse<TelemetryEventRecord> {
  trace_id: string;
  completeness: string;
}

export interface TelemetryErrorGroup {
  fingerprint: string | null;
  name: string;
  kind: string;
  count: number;
  first_seen: string;
  last_seen: string;
  example_trace_id: string;
}

export interface TelemetryMetricsSummary {
  since: string;
  until: string;
  requests: number;
  server_errors: number;
  error_rate: number;
  average_duration_ms: number | null;
  p95_duration_ms: number | null;
  basis?: string;
}

export interface TelemetryWorkerStats {
  queue_depth: number;
  dropped_events: number;
  written_events: number;
  last_success_at: string | null;
  last_error_at: string | null;
}

export interface TelemetryHealthSummary {
  status: 'ok' | 'degraded';
  database: string;
  enabled: boolean;
  environment: string;
  release: string | null;
  latest_event_at: string | null;
  retention_days: number;
  max_events: number;
  worker: TelemetryWorkerStats;
}

export interface TelemetryEventsQuery {
  kind?: string;
  level?: TelemetryLevel | '';
  trace_id?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export type FeedbackCategory = 'bug' | 'idea' | 'question';

export interface FeedbackCreateInput {
  message: string;
  category?: FeedbackCategory;
  page?: string | null;
  trace_id?: string | null;
  session_id?: string | null;
}

export interface FeedbackCreatedRecord {
  id: string;
  trace_id: string;
  created_at: string;
}

export interface TelemetryRequestOptions {
  baseUrl?: string;
  token?: string | null;
  apiKey?: string | null;
  signal?: AbortSignal;
}

export type TelemetryEventListResponse = PaginatedResponse<TelemetryEventRecord>;
export type TelemetryErrorListResponse = PaginatedResponse<TelemetryErrorGroup>;
export type TelemetryPaginationMeta = PaginationMeta;
