import { useCallback, useEffect, useState } from 'react';
import {
  fetchTelemetryEvents,
  fetchTelemetryHealth,
  fetchTelemetryMetrics,
  fetchTelemetryTrace,
} from './api';
import type {
  TelemetryEventRecord,
  TelemetryEventsQuery,
  TelemetryHealthSummary,
  TelemetryMetricsSummary,
  TelemetryPaginationMeta,
  TelemetryRequestOptions,
  TelemetryTraceResponse,
} from './types';

export interface TelemetryOverviewState {
  health: TelemetryHealthSummary | null;
  metrics: TelemetryMetricsSummary | null;
  events: TelemetryEventRecord[];
  pagination: TelemetryPaginationMeta | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

export function useTelemetryOverview(
  query: TelemetryEventsQuery = {},
  options?: TelemetryRequestOptions,
): TelemetryOverviewState {
  const baseUrl = options?.baseUrl;
  const token = options?.token;
  const apiKey = options?.apiKey;
  const kind = query.kind ?? '';
  const level = query.level ?? '';
  const limit = query.limit ?? 25;
  const offset = query.offset ?? 0;
  const search = query.q ?? '';

  const [health, setHealth] = useState<TelemetryHealthSummary | null>(null);
  const [metrics, setMetrics] = useState<TelemetryMetricsSummary | null>(null);
  const [events, setEvents] = useState<TelemetryEventRecord[]>([]);
  const [pagination, setPagination] = useState<TelemetryPaginationMeta | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState<number>(0);

  const reload = useCallback(() => {
    setRevision((prev) => prev + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const requestOptions: TelemetryRequestOptions = {
      baseUrl,
      token,
      apiKey,
      signal: controller.signal,
    };
    setLoading(true);
    setError(null);

    void Promise.all([
      fetchTelemetryHealth(requestOptions),
      fetchTelemetryMetrics(requestOptions),
      fetchTelemetryEvents(
        {
          kind: kind || undefined,
          level: level || undefined,
          q: search || undefined,
          limit,
          offset,
        },
        requestOptions,
      ),
    ])
      .then(([healthData, metricsData, eventsData]) => {
        if (controller.signal.aborted) {
          return;
        }
        setHealth(healthData);
        setMetrics(metricsData);
        setEvents(eventsData.data);
        setPagination(eventsData.pagination);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(err instanceof Error ? err.message : 'Unable to load telemetry.');
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [apiKey, baseUrl, kind, level, limit, offset, revision, search, token]);

  return { health, metrics, events, pagination, loading, error, reload };
}

export interface TraceInspectorState {
  trace: TelemetryTraceResponse | null;
  loading: boolean;
  error: string | null;
  inspectTrace: (traceId: string) => Promise<void>;
  clearTrace: () => void;
}

export function useTraceInspector(
  options?: TelemetryRequestOptions,
): TraceInspectorState {
  const baseUrl = options?.baseUrl;
  const token = options?.token;
  const apiKey = options?.apiKey;

  const [trace, setTrace] = useState<TelemetryTraceResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const inspectTrace = useCallback(
    async (traceId: string) => {
      setLoading(true);
      setError(null);
      setTrace(null);
      try {
        const result = await fetchTelemetryTrace(traceId, {
          baseUrl,
          token,
          apiKey,
        });
        setTrace(result);
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : 'Unable to load trace.');
      } finally {
        setLoading(false);
      }
    },
    [apiKey, baseUrl, token],
  );

  const clearTrace = useCallback(() => {
    setTrace(null);
    setError(null);
  }, []);

  return { trace, loading, error, inspectTrace, clearTrace };
}
