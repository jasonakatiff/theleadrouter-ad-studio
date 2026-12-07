import {
  INSTALLATION_SETUP_MACHINE,
  type InstallationSetupStatus,
} from '@adstudio/contracts';
import { apiFetch } from '@adstudio/ui';
import type {
  ApiKeyListResponse,
  ApiKeyResult,
  CreateApiKeyInput,
  CreateApiKeyResponse,
  InstallationProvidersResponse,
  InstallationStatusPayload,
  InstallationStep,
  PlatformRequestOptions,
  WorkspaceAuditListResponse,
  WorkspaceConnectionListResponse,
  WorkspaceListResponse,
  WorkspaceSummary,
} from './types';

const DEFAULT_ORIGIN = 'http://localhost:8000';

export function resolvePlatformOrigin(baseUrl?: string): string {
  const raw = (baseUrl ?? import.meta.env.VITE_API_URL ?? DEFAULT_ORIGIN).trim();
  const trimmed = raw.replace(/\/+$/, '');
  return trimmed.replace(/\/api\/v[12]$/, '');
}

export function buildPlatformHeaders(
  options?: PlatformRequestOptions,
  workspaceOverride?: string | null,
): Record<string, string> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  const token =
    options?.token !== undefined
      ? options.token
      : typeof window !== 'undefined'
        ? window.localStorage.getItem('accessToken')
        : null;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const wsId = workspaceOverride ?? options?.workspaceId ?? null;
  if (wsId && wsId.trim().length > 0) {
    headers['X-Workspace-ID'] = wsId.trim();
  }
  return headers;
}

export async function fetchWorkspaces(
  options?: PlatformRequestOptions,
  limit = 50,
  offset = 0,
): Promise<WorkspaceListResponse> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return apiFetch<WorkspaceListResponse>(`${origin}/api/v2/workspaces?${query.toString()}`, {
    method: 'GET',
    headers: buildPlatformHeaders(options),
    signal: options?.signal,
  });
}

export async function createWorkspace(
  name: string,
  options?: PlatformRequestOptions,
): Promise<WorkspaceSummary> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  return apiFetch<WorkspaceSummary>(`${origin}/api/v2/workspaces`, {
    method: 'POST',
    headers: buildPlatformHeaders(options),
    body: JSON.stringify({ name }),
    signal: options?.signal,
  });
}

export async function fetchWorkspaceConnections(
  workspaceId: string,
  options?: PlatformRequestOptions,
  limit = 50,
  offset = 0,
): Promise<WorkspaceConnectionListResponse> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  const encodedWs = encodeURIComponent(workspaceId);
  return apiFetch<WorkspaceConnectionListResponse>(
    `${origin}/api/v2/workspaces/${encodedWs}/connections?${query.toString()}`,
    {
      method: 'GET',
      headers: buildPlatformHeaders(options, workspaceId),
      signal: options?.signal,
    },
  );
}

export async function fetchWorkspaceAudit(
  workspaceId: string,
  options?: PlatformRequestOptions,
  limit = 50,
  offset = 0,
): Promise<WorkspaceAuditListResponse> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  const encodedWs = encodeURIComponent(workspaceId);
  return apiFetch<WorkspaceAuditListResponse>(
    `${origin}/api/v2/workspaces/${encodedWs}/audit?${query.toString()}`,
    {
      method: 'GET',
      headers: buildPlatformHeaders(options, workspaceId),
      signal: options?.signal,
    },
  );
}

export async function fetchApiKeys(
  options?: PlatformRequestOptions,
  limit = 50,
  offset = 0,
): Promise<ApiKeyListResponse> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return apiFetch<ApiKeyListResponse>(`${origin}/api/v1/api-keys?${query.toString()}`, {
    method: 'GET',
    headers: buildPlatformHeaders(options),
    signal: options?.signal,
  });
}

export async function createApiKey(
  input: CreateApiKeyInput,
  options?: PlatformRequestOptions,
): Promise<CreateApiKeyResponse> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  return apiFetch<CreateApiKeyResponse>(`${origin}/api/v1/api-keys`, {
    method: 'POST',
    headers: buildPlatformHeaders(options),
    body: JSON.stringify(input),
    signal: options?.signal,
  });
}

export async function revokeApiKey(
  keyId: string,
  options?: PlatformRequestOptions,
): Promise<ApiKeyResult> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  return apiFetch<ApiKeyResult>(`${origin}/api/v1/api-keys/${encodeURIComponent(keyId)}`, {
    method: 'DELETE',
    headers: buildPlatformHeaders(options),
    signal: options?.signal,
  });
}

export async function fetchInstallationStatus(
  options?: PlatformRequestOptions,
): Promise<InstallationStatusPayload> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  return apiFetch<InstallationStatusPayload>(`${origin}/api/v1/installation`, {
    method: 'GET',
    headers: buildPlatformHeaders(options),
    signal: options?.signal,
  });
}

export async function advanceInstallationSetup(
  currentStatus: InstallationSetupStatus,
  nextStatus: InstallationSetupStatus,
  step: InstallationStep,
  options?: PlatformRequestOptions,
): Promise<InstallationStatusPayload> {
  if (currentStatus !== nextStatus) {
    INSTALLATION_SETUP_MACHINE.assertTransition(currentStatus, nextStatus);
  }
  const origin = resolvePlatformOrigin(options?.baseUrl);
  return apiFetch<InstallationStatusPayload>(`${origin}/api/v1/installation`, {
    method: 'PATCH',
    headers: buildPlatformHeaders(options),
    body: JSON.stringify({ step, status: nextStatus }),
    signal: options?.signal,
  });
}

export async function fetchInstallationProviders(
  options?: PlatformRequestOptions,
): Promise<InstallationProvidersResponse> {
  const origin = resolvePlatformOrigin(options?.baseUrl);
  return apiFetch<InstallationProvidersResponse>(`${origin}/api/v1/installation/providers`, {
    method: 'GET',
    headers: buildPlatformHeaders(options),
    signal: options?.signal,
  });
}
