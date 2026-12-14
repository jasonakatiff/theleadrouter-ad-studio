import { apiFetch } from '@adstudio/ui';
import type {
  FeedbackCreateInput,
  FeedbackCreatedRecord,
  TelemetryErrorListResponse,
  TelemetryEventListResponse,
  TelemetryEventsQuery,
  TelemetryHealthSummary,
  TelemetryMetricsSummary,
  TelemetryRequestOptions,
  TelemetryTraceResponse,
} from './types';

const DEFAULT_API_BASE = 'http://localhost:8000/api/v1';

export function resolveTelemetryBaseUrl(baseUrl?: string): string {
  const raw = (baseUrl ?? import.meta.env.VITE_API_URL ?? DEFAULT_API_BASE).trim();
  const trimmed = raw.replace(/\/+$/, '');
  if (trimmed.endsWith('/telemetry')) {
    return trimmed;
  }
  if (trimmed.endsWith('/api/v1')) {
    return `${trimmed}/telemetry`;
  }
  return `${trimmed}/api/v1/telemetry`;
}

export function buildTelemetryHeaders(
  options?: TelemetryRequestOptions,
): Record<string, string> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (options?.apiKey) {
    headers['X-API-Key'] = options.apiKey;
    return headers;
  }
  const token =
    options?.token !== undefined
      ? options.token
      : typeof window !== 'undefined'
        ? window.localStorage.getItem('accessToken')
        : null;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

export async function fetchTelemetryHealth(
  options?: TelemetryRequestOptions,
): Promise<TelemetryHealthSummary> {
  const base = resolveTelemetryBaseUrl(options?.baseUrl);
  return apiFetch<TelemetryHealthSummary>(`${base}/health`, {
    method: 'GET',
    headers: buildTelemetryHeaders(options),
    signal: options?.signal,
  });
}

export async function fetchTelemetryMetrics(
  options?: TelemetryRequestOptions,
): Promise<TelemetryMetricsSummary> {
  const base = resolveTelemetryBaseUrl(options?.baseUrl);
  return apiFetch<TelemetryMetricsSummary>(`${base}/metrics`, {
    method: 'GET',
    headers: buildTelemetryHeaders(options),
    signal: options?.signal,
  });
}

export async function fetchTelemetryEvents(
  query: TelemetryEventsQuery = {},
  options?: TelemetryRequestOptions,
): Promise<TelemetryEventListResponse> {
  const base = resolveTelemetryBaseUrl(options?.baseUrl);
  const params = new URLSearchParams({
    limit: String(query.limit ?? 25),
    offset: String(query.offset ?? 0),
  });
  if (query.kind) {
    params.set('kind', query.kind);
  }
  if (query.level) {
    params.set('level', query.level);
  }
  if (query.trace_id) {
    params.set('trace_id', query.trace_id.replace(/-/g, ''));
  }
  if (query.q) {
    params.set('q', query.q);
  }
  return apiFetch<TelemetryEventListResponse>(`${base}/events?${params.toString()}`, {
    method: 'GET',
    headers: buildTelemetryHeaders(options),
    signal: options?.signal,
  });
}

export async function fetchTelemetryTrace(
  traceId: string,
  options?: TelemetryRequestOptions,
): Promise<TelemetryTraceResponse> {
  const base = resolveTelemetryBaseUrl(options?.baseUrl);
  const normalized = traceId.replace(/-/g, '').trim();
  return apiFetch<TelemetryTraceResponse>(
    `${base}/traces/${encodeURIComponent(normalized)}`,
    {
      method: 'GET',
      headers: buildTelemetryHeaders(options),
      signal: options?.signal,
    },
  );
}

export async function fetchTelemetryErrors(
  options?: TelemetryRequestOptions,
  limit = 50,
  offset = 0,
): Promise<TelemetryErrorListResponse> {
  const base = resolveTelemetryBaseUrl(options?.baseUrl);
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiFetch<TelemetryErrorListResponse>(`${base}/errors?${params.toString()}`, {
    method: 'GET',
    headers: buildTelemetryHeaders(options),
    signal: options?.signal,
  });
}

export async function submitTelemetryFeedback(
  input: FeedbackCreateInput,
  options?: TelemetryRequestOptions,
): Promise<FeedbackCreatedRecord> {
  const base = resolveTelemetryBaseUrl(options?.baseUrl);
  return apiFetch<FeedbackCreatedRecord>(`${base}/feedback`, {
    method: 'POST',
    headers: buildTelemetryHeaders(options),
    body: JSON.stringify(input),
    signal: options?.signal,
  });
}
