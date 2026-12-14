import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AnalyticsAccountsPanel, formatAnalyticsSpendMinor } from './client';

describe('analytics slice', () => {
  it('formats minor-unit analytics spend accurately without floats', () => {
    expect(formatAnalyticsSpendMinor(12345, 'USD')).toBe('USD 123.45');
    expect(formatAnalyticsSpendMinor(0, 'EUR')).toBe('EUR 0.00');
  });

  it('renders workspace analytics accounts with StatusBadge and sync action', () => {
    const onSync = vi.fn();
    render(
      <AnalyticsAccountsPanel
        accounts={[
          {
            id: 'test-acct-1',
            external_id: '999-888-7777',
            name: 'Test Google Search',
            platform: 'google',
            currency: 'USD',
            timezone: 'America/Los_Angeles',
            status: 'idle',
            enabled: true,
            can_manage: true,
            spend_minor: 4200,
            error_message: null,
          },
        ]}
        onSyncAccount={onSync}
      />,
    );

    expect(screen.getByText('Test Google Search')).toBeInTheDocument();
    expect(screen.getByText('USD 42.00')).toBeInTheDocument();
    expect(screen.getByText('Idle')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Sync Account' }));
    expect(onSync).toHaveBeenCalledWith('test-acct-1');
  });
});
