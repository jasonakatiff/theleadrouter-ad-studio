import type { PaginatedResponse } from '@adstudio/contracts';
import { apiFetch } from '@adstudio/ui';
import type { AnalyticsAccountItem, AnalyticsReportRow } from './AnalyticsAccountsPanel';

export {
  AnalyticsAccountsPanel,
  formatAnalyticsSpendMinor,
  type AnalyticsAccountItem,
  type AnalyticsAccountsPanelProps,
  type AnalyticsReportRow,
} from './AnalyticsAccountsPanel';

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';

function buildWorkspaceHeaders(
  workspaceId?: string,
  extra?: HeadersInit,
): Headers {
  const headers = new Headers(extra);
  if (workspaceId) {
    headers.set('X-Workspace-ID', workspaceId);
  }
  return headers;
}

export async function fetchAnalyticsAccounts(
  workspaceId?: string,
  init?: RequestInit,
): Promise<PaginatedResponse<AnalyticsAccountItem>> {
  return apiFetch<PaginatedResponse<AnalyticsAccountItem>>(
    `${API_URL}/analytics/accounts`,
    {
      ...init,
      headers: buildWorkspaceHeaders(workspaceId, init?.headers),
    },
  );
}

export async function fetchAnalyticsReport(
  days = 28,
  workspaceId?: string,
  init?: RequestInit,
): Promise<PaginatedResponse<AnalyticsReportRow>> {
  return apiFetch<PaginatedResponse<AnalyticsReportRow>>(
    `${API_URL}/analytics/report?days=${encodeURIComponent(String(days))}`,
    {
      ...init,
      headers: buildWorkspaceHeaders(workspaceId, init?.headers),
    },
  );
}

export async function triggerAnalyticsAccountSync(
  accountId: string,
  workspaceId?: string,
  init?: RequestInit,
): Promise<{ id: string; coalesced: boolean }> {
  return apiFetch<{ id: string; coalesced: boolean }>(
    `${API_URL}/analytics/accounts/${encodeURIComponent(accountId)}/sync`,
    {
      ...init,
      method: 'POST',
      headers: buildWorkspaceHeaders(workspaceId, init?.headers),
    },
  );
}
