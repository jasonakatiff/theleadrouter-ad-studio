import type {
  PaginatedResponse,
  PaginationMeta,
  PluginRunStatus,
} from '@adstudio/contracts';

export type { PaginatedResponse, PaginationMeta, PluginRunStatus };

export type PluginExecutionMode = 'template' | 'service';
export type PluginFieldKind = 'text' | 'textarea' | 'json';

export interface PluginRequestOptions {
  workspaceId?: string;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

export interface PluginFieldSpec {
  name: string;
  label: string;
  kind?: PluginFieldKind;
  required?: boolean;
  default?: unknown;
}

export interface PluginDocument {
  schemaVersion: 1;
  slug: string;
  name: string;
  version: string;
  description: string;
  category: string;
  execution: PluginExecutionMode;
  inputs: PluginFieldSpec[];
  configFields: PluginFieldSpec[];
  template: unknown;
}

export interface PluginInstallationRecord {
  id: string;
  document: PluginDocument;
  packageDigest: string;
  enabled: boolean;
  configuration: Record<string, unknown>;
  workerKeyPrefix: string | null;
  workerKeyExpiresAt: string | null;
  workerLastSeenAt: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface PluginEnvelope {
  data: PluginInstallationRecord;
}

export interface PluginPatchInput {
  enabled?: boolean;
  configuration?: Record<string, unknown>;
}

export interface PluginRunCreateInput {
  requestId: string;
  inputs: Record<string, unknown>;
}

export interface PluginRunRecord {
  id: string;
  pluginId: string;
  pluginName: string;
  pluginVersion: string;
  packageDigest: string;
  status: PluginRunStatus;
  inputs: Record<string, unknown>;
  configuration: Record<string, unknown>;
  output: unknown;
  error: string | null;
  createdAt: string;
  completedAt: string | null;
  expiresAt: string;
}

export interface PluginRunEnvelope {
  data: PluginRunRecord;
}

export interface WorkerKeyIssued {
  data: PluginInstallationRecord;
  workerKey: string;
}
