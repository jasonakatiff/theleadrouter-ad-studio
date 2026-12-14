import { useState, type FormEvent } from 'react';
import { StatusBadge } from '@adstudio/ui';
import type {
  FeedbackCategory,
  FeedbackCreateInput,
  TelemetryEventRecord,
  TelemetryHealthSummary,
  TelemetryLevel,
  TelemetryMetricsSummary,
} from './types';

export interface TelemetryHealthBannerProps {
  health: TelemetryHealthSummary;
  metrics?: TelemetryMetricsSummary | null;
}

export function TelemetryHealthBanner({
  health,
  metrics,
}: TelemetryHealthBannerProps) {
  const badgeStatus = !health.enabled
    ? 'disabled'
    : health.status === 'ok'
      ? 'active'
      : 'pending';
  const badgeLabel = !health.enabled
    ? 'Disabled'
    : health.status === 'ok'
      ? 'Healthy'
      : 'Degraded';

  return (
    <section
      aria-label="Collection health"
      className="bg-panel border border-line rounded-xl p-5 space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <StatusBadge status={badgeStatus} label={badgeLabel} />
          <span>
            <strong>Environment:</strong> {health.environment}
          </span>
          <span>
            <strong>Retention:</strong> {health.retention_days} days
          </span>
          <span>
            <strong>Queued:</strong> {health.worker.queue_depth}
          </span>
          <span>
            <strong>Dropped:</strong> {health.worker.dropped_events}
          </span>
        </div>
      </div>
      {metrics && (
        <p className="text-sm text-secondary">
          Last 24 hours: {metrics.requests} requests · {metrics.server_errors} server
          errors · p95{' '}
          {metrics.p95_duration_ms === null
            ? '—'
            : `${Math.round(metrics.p95_duration_ms)} ms`}
        </p>
      )}
    </section>
  );
}

function mapLevelToBadgeStatus(level: TelemetryLevel): string {
  if (level === 'error') {
    return 'error';
  }
  if (level === 'warning') {
    return 'pending';
  }
  return 'running';
}

export interface TelemetryEventTableProps {
  events: readonly TelemetryEventRecord[];
  onSelectTrace?: (traceId: string) => void;
}

export function TelemetryEventTable({
  events,
  onSelectTrace,
}: TelemetryEventTableProps) {
  if (events.length === 0) {
    return (
      <p className="text-sm text-muted">
        No matching events recorded in the selected window.
      </p>
    );
  }

  return (
    <div className="overflow-x-auto border border-line rounded-xl bg-panel">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="text-muted border-b border-line">
            <th className="px-4 py-3">Time</th>
            <th className="px-4 py-3">Event</th>
            <th className="px-4 py-3">Result</th>
            <th className="px-4 py-3">Trace</th>
          </tr>
        </thead>
        <tbody>
          {events.map((event) => (
            <tr
              key={event.id}
              className="border-b border-line-soft last:border-b-0 align-top"
            >
              <td className="px-4 py-3 whitespace-nowrap text-xs text-secondary">
                {new Date(event.created_at).toISOString()}
              </td>
              <td className="px-4 py-3">
                <span className="font-medium text-foreground">{event.name}</span>
                <span className="block text-xs text-muted">{event.kind}</span>
                {event.message && (
                  <p className="mt-1 text-secondary max-w-md break-words">
                    {event.message}
                  </p>
                )}
              </td>
              <td className="px-4 py-3">
                <StatusBadge
                  status={mapLevelToBadgeStatus(event.level)}
                  label={event.level.toUpperCase()}
                />
                {event.duration_ms !== null && (
                  <span className="block text-xs text-muted mt-1">
                    {Math.round(event.duration_ms)} ms
                  </span>
                )}
              </td>
              <td className="px-4 py-3">
                <button
                  type="button"
                  className="text-brand-ink underline font-mono text-xs"
                  onClick={() => onSelectTrace?.(event.trace_id)}
                >
                  {event.trace_id.slice(0, 12)}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export interface FeedbackSubmissionFormProps {
  page?: string;
  onSubmit: (payload: FeedbackCreateInput) => Promise<void> | void;
}

export function FeedbackSubmissionForm({
  page,
  onSubmit,
}: FeedbackSubmissionFormProps) {
  const [category, setCategory] = useState<FeedbackCategory>('bug');
  const [message, setMessage] = useState<string>('');
  const [submitting, setSubmitting] = useState<boolean>(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = message.trim();
    if (trimmed.length < 3) {
      return;
    }
    setSubmitting(true);
    try {
      await onSubmit({
        category,
        message: trimmed,
        page: page ?? null,
      });
      setMessage('');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form
      onSubmit={(e) => void handleSubmit(e)}
      className="bg-panel border border-line rounded-xl p-5 space-y-4"
    >
      <div>
        <label
          htmlFor="telemetry-feedback-category"
          className="block text-sm font-medium text-foreground mb-1"
        >
          Category
        </label>
        <select
          id="telemetry-feedback-category"
          value={category}
          onChange={(e) => setCategory(e.target.value as FeedbackCategory)}
          className="border border-line-strong rounded-lg px-3 py-2 bg-panel text-sm"
        >
          <option value="bug">Bug</option>
          <option value="idea">Idea</option>
          <option value="question">Question</option>
        </select>
      </div>
      <div>
        <label
          htmlFor="telemetry-feedback-message"
          className="block text-sm font-medium text-foreground mb-1"
        >
          Feedback details
        </label>
        <textarea
          id="telemetry-feedback-message"
          required
          minLength={3}
          maxLength={2000}
          rows={3}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          className="w-full border border-line-strong rounded-lg px-3 py-2 bg-panel text-sm"
        />
      </div>
      <button
        type="submit"
        disabled={submitting || message.trim().length < 3}
        className="px-4 py-2 text-sm font-medium text-white bg-brand-600 rounded-lg hover:bg-brand-700 disabled:opacity-50"
      >
        Send feedback
      </button>
    </form>
  );
}
