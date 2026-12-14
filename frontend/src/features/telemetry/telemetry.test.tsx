import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiRequestError } from '@adstudio/ui';
import {
  FeedbackSubmissionForm,
  TelemetryEventTable,
  TelemetryHealthBanner,
  fetchTelemetryTrace,
  submitTelemetryFeedback,
  useTelemetryOverview,
  useTraceInspector,
} from './index';
import * as telemetryClient from './client';

function TelemetryOverviewHarness({ token }: { token: string }) {
  const { health, metrics, events, loading, error } = useTelemetryOverview(
    { level: 'error', limit: 10, offset: 0 },
    { baseUrl: 'http://localhost:8000/api/v1', token },
  );
  const { trace, inspectTrace } = useTraceInspector({
    baseUrl: 'http://localhost:8000/api/v1',
    token,
  });

  if (loading) {
    return <p>Loading diagnostics</p>;
  }
  if (error) {
    return <p role="alert">{error}</p>;
  }
  return (
    <div>
      {health && <TelemetryHealthBanner health={health} metrics={metrics} />}
      <TelemetryEventTable events={events} onSelectTrace={(id) => void inspectTrace(id)} />
      {trace && <p>Trace count: {trace.pagination.total}</p>}
    </div>
  );
}

describe('telemetry feature slice', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('re-exports browser-safe telemetry client symbols from index front door', () => {
    expect(telemetryClient.fetchTelemetryTrace).toBe(fetchTelemetryTrace);
    expect(telemetryClient.submitTelemetryFeedback).toBe(submitTelemetryFeedback);
    expect(telemetryClient.TelemetryHealthBanner).toBe(TelemetryHealthBanner);
    expect(telemetryClient.TelemetryEventTable).toBe(TelemetryEventTable);
    expect(telemetryClient.FeedbackSubmissionForm).toBe(FeedbackSubmissionForm);
  });

  it('normalizes hyphenated trace IDs and handles structured API errors', async () => {
    const rawUuid = '11111111-2222-3333-4444-555555555555';
    const expectedHex = '11111111222233334444555555555555';

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: [],
          pagination: { total: 0, limit: 200, offset: 0, hasMore: false },
          trace_id: expectedHex,
          completeness: 'Best effort',
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );

    const trace = await fetchTelemetryTrace(rawUuid, {
      baseUrl: 'http://localhost:8000/api/v1',
      token: 'test-admin-token',
    });
    expect(trace.trace_id).toBe(expectedHex);
    expect((fetchMock.mock.calls[0] as [string])[0]).toBe(
      `http://localhost:8000/api/v1/telemetry/traces/${expectedHex}`,
    );

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: 'ADMIN_REQUIRED',
            message: 'Active administrator access required.',
            details: null,
          },
        }),
        { status: 403, headers: { 'content-type': 'application/json' } },
      ),
    );

    await expect(
      fetchTelemetryTrace(rawUuid, {
        baseUrl: 'http://localhost:8000/api/v1',
        token: 'test-viewer-token',
      }),
    ).rejects.toBeInstanceOf(ApiRequestError);
  });

  it('loads overview health, metrics, events, and trace timeline with StatusBadge tones', async () => {
    const traceHex = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            status: 'ok',
            database: 'reachable',
            enabled: true,
            environment: 'test',
            release: '2.0.0-rc.1',
            latest_event_at: '2026-09-08T12:00:00Z',
            retention_days: 30,
            max_events: 50000,
            worker: {
              queue_depth: 2,
              dropped_events: 0,
              written_events: 48,
              last_success_at: '2026-09-08T12:00:00Z',
              last_error_at: null,
            },
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            since: '2026-09-07T12:00:00Z',
            until: '2026-09-08T12:00:00Z',
            requests: 120,
            server_errors: 1,
            error_rate: 0.008,
            average_duration_ms: 42.3,
            p95_duration_ms: 110.4,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            data: [
              {
                id: 'test-evt-1',
                created_at: '2026-09-08T12:00:00Z',
                trace_id: traceHex,
                span_id: 'bbbbbbbbbbbbbbbb',
                parent_span_id: null,
                request_id: null,
                session_id: null,
                user_id: 'test-user-1',
                kind: 'exception',
                level: 'error',
                name: 'provider.timeout',
                message: 'test-upstream request timed out',
                duration_ms: 1502,
                status_code: 504,
                fingerprint: null,
                attributes: { provider: 'meta' },
                environment: 'test',
                release: '2.0.0-rc.1',
              },
            ],
            pagination: { total: 1, limit: 10, offset: 0, hasMore: false },
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            data: [],
            pagination: { total: 3, limit: 200, offset: 0, hasMore: false },
            trace_id: traceHex,
            completeness: 'Best effort',
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      );

    render(<TelemetryOverviewHarness token="test-admin-token" />);

    await waitFor(() => {
      expect(screen.getByText('provider.timeout')).toBeInTheDocument();
    });
    expect(screen.getByText('Healthy').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'success',
    );
    expect(screen.getByText('ERROR').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'danger',
    );

    fireEvent.click(screen.getByRole('button', { name: traceHex.slice(0, 12) }));
    await waitFor(() => {
      expect(screen.getByText('Trace count: 3')).toBeInTheDocument();
    });
  });

  it('submits structured user feedback through FeedbackSubmissionForm', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          id: 'test-fb-1',
          trace_id: 'cccccccccccccccccccccccccccccccc',
          created_at: '2026-09-08T12:05:00Z',
        }),
        { status: 201, headers: { 'content-type': 'application/json' } },
      ),
    );

    const onSubmitted = vi.fn();
    render(
      <FeedbackSubmissionForm
        page="/campaigns"
        onSubmit={async (payload) => {
          const created = await submitTelemetryFeedback(payload, {
            baseUrl: 'http://localhost:8000/api/v1',
            token: 'test-admin-token',
          });
          onSubmitted(created.id);
        }}
      />,
    );

    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'idea' } });
    fireEvent.change(screen.getByLabelText('Feedback details'), {
      target: { value: 'test-feedback add bulk export filter' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send feedback' }));

    await waitFor(() => {
      expect(onSubmitted).toHaveBeenCalledWith('test-fb-1');
    });
  });
});
