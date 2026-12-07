import type { PaginatedResponse } from '@adstudio/contracts';
import { apiFetch } from '@adstudio/ui';
import type {
  ConnectionHealthState,
  DisconnectResponse,
  GoogleAdsAccountListResponse,
  GoogleAdsConnectedStatus,
  GoogleAdsConnectionStatus,
  LeadRouterCampaign,
  LeadRouterConnectionEnvelope,
  LeadRouterConnectionInput,
  LeadRouterConnectionMetadata,
  LeadRouterDefaultEnvelope,
  LeadRouterDefaultInput,
  LeadRouterDefaultMetadata,
  LeadRouterResourceType,
  OAuthStartResponse,
  TikTokAdsAccountListResponse,
  TikTokAdsConnectedStatus,
  TikTokAdsConnectionStatus,
  WorkspaceRequestOptions,
} from './types';

export function buildWorkspaceHeaders(
  options?: WorkspaceRequestOptions,
  hasJsonBody = false,
): Record<string, string> {
  const headers: Record<string, string> = Object.assign({}, options?.headers ?? {});
  if (hasJsonBody && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  const wsId = options?.workspaceId?.trim();
  if (wsId) {
    headers['X-Workspace-ID'] = wsId;
  }
  return headers;
}

function buildInit(
  method: string,
  options?: WorkspaceRequestOptions,
  body?: unknown,
): RequestInit {
  const hasBody = body !== undefined;
  const init: RequestInit = {
    method,
    headers: buildWorkspaceHeaders(options, hasBody),
  };
  if (hasBody) {
    init.body = JSON.stringify(body);
  }
  if (options?.signal) {
    init.signal = options.signal;
  }
  return init;
}

export function deriveGoogleConnectionState(
  status: GoogleAdsConnectionStatus,
  availableCount = 0,
): ConnectionHealthState {
  if (status.connected) {
    return 'connected';
  }
  if (availableCount > 0) {
    return 'selection_required';
  }
  return 'disconnected';
}

export function deriveTikTokConnectionState(
  status: TikTokAdsConnectionStatus,
  availableCount = 0,
): ConnectionHealthState {
  if (status.connected) {
    return 'connected';
  }
  if (availableCount > 0) {
    return 'selection_required';
  }
  return 'disconnected';
}

export function deriveLeadRouterConnectionState(
  connection: LeadRouterConnectionMetadata | null,
): ConnectionHealthState {
  return connection ? 'connected' : 'disconnected';
}

export function startGoogleOAuth(
  options?: WorkspaceRequestOptions,
): Promise<OAuthStartResponse> {
  return apiFetch<OAuthStartResponse>(
    '/api/v1/google-ads/oauth/start',
    buildInit('GET', options),
  );
}

export function fetchGoogleConnection(
  options?: WorkspaceRequestOptions,
): Promise<GoogleAdsConnectionStatus> {
  return apiFetch<GoogleAdsConnectionStatus>(
    '/api/v1/google-ads/connection',
    buildInit('GET', options),
  );
}

export function listGoogleConnections(
  options?: WorkspaceRequestOptions,
): Promise<GoogleAdsAccountListResponse> {
  return apiFetch<GoogleAdsAccountListResponse>(
    '/api/v1/google-ads/connections',
    buildInit('GET', options),
  );
}

export function selectGoogleConnection(
  customerId: string,
  options?: WorkspaceRequestOptions,
): Promise<GoogleAdsConnectedStatus> {
  return apiFetch<GoogleAdsConnectedStatus>(
    '/api/v1/google-ads/connection/select',
    buildInit('POST', options, { customer_id: customerId }),
  );
}

export function disconnectGoogleConnection(
  options?: WorkspaceRequestOptions,
): Promise<DisconnectResponse> {
  return apiFetch<DisconnectResponse>(
    '/api/v1/google-ads/connection',
    buildInit('DELETE', options),
  );
}

export function startTikTokOAuth(
  options?: WorkspaceRequestOptions,
): Promise<OAuthStartResponse> {
  return apiFetch<OAuthStartResponse>(
    '/api/v1/tiktok-ads/oauth/start',
    buildInit('GET', options),
  );
}

export function fetchTikTokConnection(
  options?: WorkspaceRequestOptions,
): Promise<TikTokAdsConnectionStatus> {
  return apiFetch<TikTokAdsConnectionStatus>(
    '/api/v1/tiktok-ads/connection',
    buildInit('GET', options),
  );
}

export function listTikTokConnections(
  options?: WorkspaceRequestOptions,
): Promise<TikTokAdsAccountListResponse> {
  return apiFetch<TikTokAdsAccountListResponse>(
    '/api/v1/tiktok-ads/connections',
    buildInit('GET', options),
  );
}

export function selectTikTokConnection(
  advertiserId: string,
  options?: WorkspaceRequestOptions,
): Promise<TikTokAdsConnectedStatus> {
  return apiFetch<TikTokAdsConnectedStatus>(
    '/api/v1/tiktok-ads/connection/select',
    buildInit('POST', options, { advertiser_id: advertiserId }),
  );
}

export function disconnectTikTokConnection(
  options?: WorkspaceRequestOptions,
): Promise<DisconnectResponse> {
  return apiFetch<DisconnectResponse>(
    '/api/v1/tiktok-ads/connection',
    buildInit('DELETE', options),
  );
}

export function fetchLeadRouterConnection(
  options?: WorkspaceRequestOptions,
): Promise<LeadRouterConnectionEnvelope> {
  return apiFetch<LeadRouterConnectionEnvelope>(
    '/api/v1/leadrouter/connection',
    buildInit('GET', options),
  );
}

export function connectLeadRouter(
  input: LeadRouterConnectionInput,
  options?: WorkspaceRequestOptions,
): Promise<LeadRouterConnectionEnvelope> {
  return apiFetch<LeadRouterConnectionEnvelope>(
    '/api/v1/leadrouter/connection',
    buildInit('PUT', options, {
      apiKey: input.apiKey,
      accountType: input.accountType ?? 'partner',
    }),
  );
}

export function disconnectLeadRouter(
  options?: WorkspaceRequestOptions,
): Promise<LeadRouterConnectionEnvelope> {
  return apiFetch<LeadRouterConnectionEnvelope>(
    '/api/v1/leadrouter/connection',
    buildInit('DELETE', options),
  );
}

export function listLeadRouterCampaigns(
  params?: { limit?: number; offset?: number; connectionId?: string },
  options?: WorkspaceRequestOptions,
): Promise<PaginatedResponse<LeadRouterCampaign>> {
  const search = new URLSearchParams();
  if (params?.limit !== undefined) {
    search.set('limit', String(params.limit));
  }
  if (params?.offset !== undefined) {
    search.set('offset', String(params.offset));
  }
  if (params?.connectionId) {
    search.set('connectionId', params.connectionId);
  }
  const query = search.toString();
  const url = query
    ? `/api/v1/leadrouter/campaigns?${query}`
    : '/api/v1/leadrouter/campaigns';
  return apiFetch<PaginatedResponse<LeadRouterCampaign>>(
    url,
    buildInit('GET', options),
  );
}

export function listLeadRouterDefaults(
  params?: { limit?: number; offset?: number },
  options?: WorkspaceRequestOptions,
): Promise<PaginatedResponse<LeadRouterDefaultMetadata>> {
  const search = new URLSearchParams();
  if (params?.limit !== undefined) {
    search.set('limit', String(params.limit));
  }
  if (params?.offset !== undefined) {
    search.set('offset', String(params.offset));
  }
  const query = search.toString();
  const url = query
    ? `/api/v1/leadrouter/defaults?${query}`
    : '/api/v1/leadrouter/defaults';
  return apiFetch<PaginatedResponse<LeadRouterDefaultMetadata>>(
    url,
    buildInit('GET', options),
  );
}

export function resolveLeadRouterDefault(
  params: { productId?: string; brandId?: string },
  options?: WorkspaceRequestOptions,
): Promise<LeadRouterDefaultEnvelope> {
  const search = new URLSearchParams();
  if (params.productId) {
    search.set('productId', params.productId);
  }
  if (params.brandId) {
    search.set('brandId', params.brandId);
  }
  const query = search.toString();
  const url = query
    ? `/api/v1/leadrouter/defaults/resolve?${query}`
    : '/api/v1/leadrouter/defaults/resolve';
  return apiFetch<LeadRouterDefaultEnvelope>(url, buildInit('GET', options));
}

export function saveLeadRouterDefault(
  resourceType: LeadRouterResourceType,
  resourceId: string,
  input: LeadRouterDefaultInput,
  options?: WorkspaceRequestOptions,
): Promise<LeadRouterDefaultEnvelope> {
  return apiFetch<LeadRouterDefaultEnvelope>(
    `/api/v1/leadrouter/defaults/${encodeURIComponent(resourceType)}/${encodeURIComponent(resourceId)}`,
    buildInit('PUT', options, input),
  );
}

export function removeLeadRouterDefault(
  resourceType: LeadRouterResourceType,
  resourceId: string,
  options?: WorkspaceRequestOptions,
): Promise<LeadRouterDefaultEnvelope> {
  return apiFetch<LeadRouterDefaultEnvelope>(
    `/api/v1/leadrouter/defaults/${encodeURIComponent(resourceType)}/${encodeURIComponent(resourceId)}`,
    buildInit('DELETE', options),
  );
}
