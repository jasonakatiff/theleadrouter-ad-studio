import type { PaginatedResponse } from '@adstudio/contracts';
import { apiFetch } from '@adstudio/ui';
import type { DeliveryJobItem } from './DeliveryJobStatusCard';

export {
  DeliveryJobStatusCard,
  canCancelDeliveryJob,
  canRetryDeliveryJob,
  formatBudgetMinor,
  type DeliveryJobItem,
  type DeliveryJobStatusCardProps,
} from './DeliveryJobStatusCard';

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

export async function fetchDeliveryJobs(
  workspaceId?: string,
  init?: RequestInit,
): Promise<PaginatedResponse<DeliveryJobItem>> {
  return apiFetch<PaginatedResponse<DeliveryJobItem>>(
    `${API_URL}/delivery/jobs`,
    {
      ...init,
      headers: buildWorkspaceHeaders(workspaceId, init?.headers),
    },
  );
}

export async function cancelDeliveryJobRequest(
  jobId: string,
  workspaceId?: string,
  init?: RequestInit,
): Promise<DeliveryJobItem> {
  return apiFetch<DeliveryJobItem>(
    `${API_URL}/delivery/jobs/${encodeURIComponent(jobId)}/cancel`,
    {
      ...init,
      method: 'POST',
      headers: buildWorkspaceHeaders(workspaceId, init?.headers),
    },
  );
}

export async function retryDeliveryJobRequest(
  jobId: string,
  failureId: string,
  workspaceId?: string,
  init?: RequestInit,
): Promise<DeliveryJobItem> {
  const headers = buildWorkspaceHeaders(workspaceId, init?.headers);
  headers.set('Content-Type', 'application/json');
  return apiFetch<DeliveryJobItem>(
    `${API_URL}/delivery/jobs/${encodeURIComponent(jobId)}/retry`,
    {
      ...init,
      method: 'POST',
      headers,
      body: JSON.stringify({ failure_id: failureId }),
    },
  );
}
