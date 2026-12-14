import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import {
  DeliveryJobStatusCard,
  canCancelDeliveryJob,
  canRetryDeliveryJob,
  formatBudgetMinor,
} from './client';

describe('delivery slice', () => {
  it('enforces DELIVERY_JOB_MACHINE transitions and minor-unit money formatting', () => {
    expect(canCancelDeliveryJob('queued')).toBe(true);
    expect(canCancelDeliveryJob('working')).toBe(false);
    expect(canCancelDeliveryJob('succeeded')).toBe(false);

    expect(
      canRetryDeliveryJob({
        status: 'failed',
        retry_allowed: true,
        failure_id: 'test-fail-1',
      }),
    ).toBe(true);
    expect(
      canRetryDeliveryJob({
        status: 'needs_reconciliation',
        retry_allowed: true,
        failure_id: 'test-fail-2',
      }),
    ).toBe(false);

    expect(formatBudgetMinor(2550, 'USD')).toBe('USD 25.50');
    expect(formatBudgetMinor(null, 'USD')).toBe('Unset');
  });

  it('renders status badge and opens custom confirmation modal before cancelling queued job', () => {
    const onCancel = vi.fn();
    render(
      <DeliveryJobStatusCard
        job={{
          id: 'test-job-1',
          name: 'Test Solar Launch',
          account_id: 'act_123456',
          kind: 'launch',
          status: 'queued',
          stage: 'ad',
          daily_budget_minor: 5000,
          retry_allowed: false,
          failure_id: null,
          error_message: null,
        }}
        onCancel={onCancel}
      />,
    );

    expect(screen.getByText('Test Solar Launch')).toBeInTheDocument();
    expect(screen.getByText('USD 50.00')).toBeInTheDocument();
    expect(screen.getByText('Queued')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cancel Job' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Confirm Cancel' }));
    expect(onCancel).toHaveBeenCalledWith('test-job-1');
  });
});
