import React from 'react';
import { formatMinorUnits } from '@adstudio/contracts';
import { StatusBadge } from '@adstudio/ui';

export interface AnalyticsAccountItem {
  id: string;
  external_id: string;
  name: string;
  platform: 'google' | 'tiktok';
  currency: string;
  timezone: string;
  status: string;
  enabled: boolean;
  can_manage: boolean;
  spend_minor?: number;
  error_message: string | null;
}

export interface AnalyticsReportRow {
  id: string;
  name: string;
  platform: 'meta' | 'google' | 'tiktok';
  account_id: string;
  currency: string;
  timezone: string;
  report_date: string;
  impressions: string;
  clicks: string;
  spend: string;
}

export function formatAnalyticsSpendMinor(
  spendMinor: number,
  currency = 'USD',
  decimals = 2,
): string {
  return `${currency} ${formatMinorUnits(spendMinor, decimals)}`;
}

export interface AnalyticsAccountsPanelProps {
  accounts: AnalyticsAccountItem[];
  onSyncAccount?: (accountId: string) => void;
}

export function AnalyticsAccountsPanel({
  accounts,
  onSyncAccount,
}: AnalyticsAccountsPanelProps) {
  if (accounts.length === 0) {
    return (
      <div className="bg-subtle border border-line rounded-xl p-6 text-center text-sm text-muted">
        No analytics accounts connected in this workspace.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {accounts.map((account) => (
        <div
          key={account.id}
          className="bg-panel border border-line rounded-xl p-4 flex items-center justify-between gap-4"
        >
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h4 className="font-semibold text-foreground truncate">
                {account.name}
              </h4>
              <StatusBadge status={account.status} />
            </div>
            <p className="text-xs text-muted mt-1">
              {account.platform.toUpperCase()} · {account.external_id} ·{' '}
              {account.timezone}
            </p>
            {account.error_message && (
              <p className="text-xs text-danger mt-1">{account.error_message}</p>
            )}
          </div>

          <div className="flex items-center gap-3 flex-shrink-0">
            {typeof account.spend_minor === 'number' && (
              <span className="text-sm font-medium text-foreground">
                {formatAnalyticsSpendMinor(account.spend_minor, account.currency)}
              </span>
            )}
            {onSyncAccount && account.can_manage && (
              <button
                type="button"
                onClick={() => onSyncAccount(account.id)}
                className="px-3 py-1.5 text-xs font-medium text-secondary bg-inset border border-line rounded-lg hover:bg-soft"
              >
                Sync Account
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
