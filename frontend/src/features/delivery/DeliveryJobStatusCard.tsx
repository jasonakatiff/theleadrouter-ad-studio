import React, { useState } from 'react';
import {
  DELIVERY_JOB_MACHINE,
  formatMinorUnits,
  type DeliveryJobStatus,
} from '@adstudio/contracts';
import { ConfirmationModal, StatusBadge } from '@adstudio/ui';

export interface DeliveryJobItem {
  id: string;
  name: string;
  account_id: string;
  kind: string;
  status: DeliveryJobStatus;
  stage: string;
  daily_budget_minor?: number | null;
  retry_allowed: boolean;
  failure_id: string | null;
  error_message: string | null;
}

export function canCancelDeliveryJob(status: DeliveryJobStatus): boolean {
  return DELIVERY_JOB_MACHINE.canTransition(status, 'cancelled');
}

export function canRetryDeliveryJob(
  job: Pick<DeliveryJobItem, 'status' | 'retry_allowed' | 'failure_id'>,
): boolean {
  return (
    DELIVERY_JOB_MACHINE.canTransition(job.status, 'queued') &&
    Boolean(job.retry_allowed && job.failure_id)
  );
}

export function formatBudgetMinor(
  amountMinor: number | null | undefined,
  currency = 'USD',
  decimals = 2,
): string {
  if (amountMinor === null || amountMinor === undefined) {
    return 'Unset';
  }
  return `${currency} ${formatMinorUnits(amountMinor, decimals)}`;
}

export interface DeliveryJobStatusCardProps {
  job: DeliveryJobItem;
  currency?: string;
  onCancel?: (jobId: string) => void;
  onRetry?: (jobId: string, failureId: string) => void;
}

export function DeliveryJobStatusCard({
  job,
  currency = 'USD',
  onCancel,
  onRetry,
}: DeliveryJobStatusCardProps) {
  const [confirmCancelOpen, setConfirmCancelOpen] = useState(false);

  return (
    <div className="bg-panel border border-line rounded-xl p-4 space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h4 className="font-semibold text-foreground">{job.name}</h4>
          <p className="text-xs text-muted">
            Account {job.account_id} · Stage {job.stage}
          </p>
        </div>
        <StatusBadge status={job.status} />
      </div>

      <div className="flex items-center justify-between text-sm">
        <span className="text-secondary">Daily Budget</span>
        <span className="font-medium text-foreground">
          {formatBudgetMinor(job.daily_budget_minor, currency)}
        </span>
      </div>

      {job.error_message && (
        <p className="text-xs text-danger bg-danger-soft rounded-lg p-2">
          {job.error_message}
        </p>
      )}

      <div className="flex items-center justify-end gap-2">
        {onRetry && canRetryDeliveryJob(job) && job.failure_id && (
          <button
            type="button"
            onClick={() => onRetry(job.id, job.failure_id as string)}
            className="px-3 py-1.5 text-xs font-medium text-white bg-brand rounded-lg hover:bg-brand-hover"
          >
            Retry Job
          </button>
        )}
        {onCancel && canCancelDeliveryJob(job.status) && (
          <button
            type="button"
            onClick={() => setConfirmCancelOpen(true)}
            className="px-3 py-1.5 text-xs font-medium text-danger bg-panel border border-danger-line rounded-lg hover:bg-danger-soft"
          >
            Cancel Job
          </button>
        )}
      </div>

      <ConfirmationModal
        open={confirmCancelOpen}
        title="Cancel Queued Job"
        description={`Cancel queued delivery job "${job.name}"? Confirmed media objects remain preserved.`}
        confirmLabel="Confirm Cancel"
        cancelLabel="Keep Queued"
        variant="danger"
        onConfirm={() => {
          setConfirmCancelOpen(false);
          onCancel?.(job.id);
        }}
        onClose={() => setConfirmCancelOpen(false)}
      />
    </div>
  );
}
