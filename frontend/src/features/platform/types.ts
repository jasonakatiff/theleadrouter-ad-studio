import type { InstallationSetupStatus, PaginatedResponse, PaginationMeta } from '@adstudio/contracts';

export type WorkspaceRole = 'viewer' | 'creative_editor' | 'buyer' | 'publisher' | 'admin';

export interface WorkspaceSummary {
  id: string;
  name: string;
  role: WorkspaceRole;
  created_at: string | null;
}

export interface WorkspaceMember {
  user_id: string;
  name: string | null;
  email: string;
  role: WorkspaceRole;
  is_active: boolean;
  user_active: boolean;
}

export type WorkspaceConnectionState = 'connected' | 'unavailable';

export interface WorkspaceConnection {
  id: string;
  workspace_id: string;
  provider: 'meta';
  external_account_id: string;
  account_name: string | null;
  can_sync: boolean;
  state: WorkspaceConnectionState;
  created_at: string | null;
}

export interface WorkspaceAuditRecord {
  id: string;
  actor_user_id: string | null;
  action: string;
  resource_id: string;
  details: Record<string, unknown>;
  created_at: string | null;
}

export type ApiKeyAccess = 'read' | 'write' | 'telemetry';

export interface ApiKeyRecord {
  id: string;
  name: string;
  prefix: string | null;
  scopes: string[];
  createdAt: string | null;
  lastUsedAt: string | null;
  expiresAt: string | null;
  revokedAt: string | null;
}

export interface CreateApiKeyInput {
  name: string;
  access?: ApiKeyAccess;
  expiresInDays?: number;
}

export interface ApiKeyResult {
  data: ApiKeyRecord;
}

export interface CreateApiKeyResponse extends ApiKeyResult {
  apiKey: string;
}

export type InstallationStep = 'welcome' | 'providers' | 'brand' | 'create';

export interface InstallationCapabilities {
  image_generation: boolean;
  copy_generation: boolean;
  [key: string]: boolean;
}

export interface InstallationStatusPayload {
  initialized: boolean;
  setup_required: boolean;
  status: InstallationSetupStatus;
  step: InstallationStep;
  can_manage: boolean;
  capabilities: InstallationCapabilities;
}

export interface InstallationProviderView {
  provider: string;
  status: string;
  configured: boolean;
  message?: string | null;
}

export interface PlatformRequestOptions {
  baseUrl?: string;
  token?: string | null;
  workspaceId?: string | null;
  signal?: AbortSignal;
}

export type WorkspaceListResponse = PaginatedResponse<WorkspaceSummary>;
export type WorkspaceConnectionListResponse = PaginatedResponse<WorkspaceConnection>;
export type WorkspaceAuditListResponse = PaginatedResponse<WorkspaceAuditRecord>;
export type ApiKeyListResponse = PaginatedResponse<ApiKeyRecord>;
export type InstallationProvidersResponse = PaginatedResponse<InstallationProviderView>;
export type PlatformPaginationMeta = PaginationMeta;
