export type StatusTone = 'success' | 'warning' | 'info' | 'danger' | 'neutral';

export interface StatusBadgeProps {
  status: string;
  label?: string;
  className?: string;
}

const SUCCESS_STATUSES = new Set([
  'active',
  'connected',
  'succeeded',
  'complete',
  'completed',
  'ready',
  'sent',
  'online',
  'enabled',
]);

const WARNING_STATUSES = new Set([
  'queued',
  'pending',
  'deferred',
  'waiting',
  'saved_unverified',
  'needs_reconciliation',
  'insufficient_credit',
  'temporarily_unavailable',
  'blocked',
]);

const INFO_STATUSES = new Set([
  'working',
  'running',
  'in_progress',
  'scraping',
  'syncing',
]);

const DANGER_STATUSES = new Set([
  'failed',
  'invalid',
  'revoked',
  'error',
  'expired',
  'disconnected',
]);

const NEUTRAL_STATUSES = new Set([
  'paused',
  'idle',
  'archived',
  'cancelled',
  'canceled',
  'not_configured',
  'disabled',
  'draft',
]);

const TONE_CLASSES: Record<StatusTone, string> = {
  success: 'bg-success-soft text-success border-success-line',
  warning: 'bg-warning-soft text-warning border-warning-line',
  info: 'bg-info-soft text-info border-info-line',
  danger: 'bg-danger-soft text-danger border-danger-line',
  neutral: 'bg-subtle text-secondary border-line',
};

export function getStatusTone(status: string): StatusTone {
  const normalized = status.trim().toLowerCase();
  if (SUCCESS_STATUSES.has(normalized)) {
    return 'success';
  }
  if (WARNING_STATUSES.has(normalized)) {
    return 'warning';
  }
  if (INFO_STATUSES.has(normalized)) {
    return 'info';
  }
  if (DANGER_STATUSES.has(normalized)) {
    return 'danger';
  }
  if (NEUTRAL_STATUSES.has(normalized)) {
    return 'neutral';
  }
  return 'neutral';
}

function formatStatusLabel(status: string): string {
  const cleaned = status.trim().replace(/[_-]+/g, ' ').toLowerCase();
  if (cleaned.length === 0) {
    return 'Unknown';
  }
  return `${cleaned.charAt(0).toUpperCase()}${cleaned.slice(1)}`;
}

export function StatusBadge({ status, label, className = '' }: StatusBadgeProps) {
  const normalized = status.trim().toLowerCase();
  const tone = getStatusTone(normalized);
  const displayLabel = label ?? formatStatusLabel(status);
  const classes = [
    'inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border',
    TONE_CLASSES[tone],
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <span data-tone={tone} data-status={normalized} className={classes}>
      {displayLabel}
    </span>
  );
}
