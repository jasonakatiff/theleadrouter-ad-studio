import {
  PLUGIN_RUN_MACHINE,
  type PaginatedResponse,
  type PluginRunStatus,
} from '@adstudio/contracts';
import { apiFetch } from '@adstudio/ui';
import type {
  PluginDocument,
  PluginEnvelope,
  PluginInstallationRecord,
  PluginPatchInput,
  PluginRequestOptions,
  PluginRunCreateInput,
  PluginRunEnvelope,
  PluginRunRecord,
  WorkerKeyIssued,
} from './types';

export { PLUGIN_RUN_MACHINE };

export function buildPluginHeaders(
  options?: PluginRequestOptions,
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
  options?: PluginRequestOptions,
  body?: unknown,
): RequestInit {
  const hasBody = body !== undefined;
  const init: RequestInit = {
    method,
    headers: buildPluginHeaders(options, hasBody),
  };
  if (hasBody) {
    init.body = JSON.stringify(body);
  }
  if (options?.signal) {
    init.signal = options.signal;
  }
  return init;
}

export function isPendingPluginRun(status: PluginRunStatus): boolean {
  return status === 'queued' || status === 'running';
}

export function canClaimPluginRun(status: PluginRunStatus): boolean {
  return PLUGIN_RUN_MACHINE.canTransition(status, 'running');
}

export function canCancelPluginRun(status: PluginRunStatus): boolean {
  return PLUGIN_RUN_MACHINE.canTransition(status, 'cancelled');
}

export function assertPluginRunTransition(
  from: PluginRunStatus,
  to: PluginRunStatus,
): void {
  PLUGIN_RUN_MACHINE.assertTransition(from, to);
}

export function applyOptimisticCancel(
  run: PluginRunRecord,
  cancelledAtIso: string,
): PluginRunRecord {
  PLUGIN_RUN_MACHINE.assertTransition(run.status, 'cancelled');
  return Object.assign({}, run, {
    status: 'cancelled' as const,
    completedAt: cancelledAtIso,
  });
}

export function validatePluginPackage(
  document: PluginDocument,
  options?: PluginRequestOptions,
): Promise<PluginDocument> {
  return apiFetch<PluginDocument>(
    '/api/v1/plugins/validate',
    buildInit('POST', options, document),
  );
}

export function listPluginExamples(
  options?: PluginRequestOptions,
): Promise<PluginDocument[]> {
  return apiFetch<PluginDocument[]>(
    '/api/v1/plugins/examples',
    buildInit('GET', options),
  );
}

export function listPlugins(
  params?: { limit?: number; offset?: number },
  options?: PluginRequestOptions,
): Promise<PaginatedResponse<PluginInstallationRecord>> {
  const search = new URLSearchParams();
  if (params?.limit !== undefined) {
    search.set('limit', String(params.limit));
  }
  if (params?.offset !== undefined) {
    search.set('offset', String(params.offset));
  }
  const query = search.toString();
  const url = query ? `/api/v1/plugins?${query}` : '/api/v1/plugins';
  return apiFetch<PaginatedResponse<PluginInstallationRecord>>(
    url,
    buildInit('GET', options),
  );
}

export function installPlugin(
  document: PluginDocument,
  options?: PluginRequestOptions,
): Promise<PluginEnvelope> {
  return apiFetch<PluginEnvelope>(
    '/api/v1/plugins',
    buildInit('POST', options, document),
  );
}

export function getPlugin(
  pluginId: string,
  options?: PluginRequestOptions,
): Promise<PluginEnvelope> {
  return apiFetch<PluginEnvelope>(
    `/api/v1/plugins/${encodeURIComponent(pluginId)}`,
    buildInit('GET', options),
  );
}

export function updatePlugin(
  pluginId: string,
  patch: PluginPatchInput,
  options?: PluginRequestOptions,
): Promise<PluginEnvelope> {
  return apiFetch<PluginEnvelope>(
    `/api/v1/plugins/${encodeURIComponent(pluginId)}`,
    buildInit('PATCH', options, patch),
  );
}

export function uninstallPlugin(
  pluginId: string,
  options?: PluginRequestOptions,
): Promise<PluginEnvelope> {
  return apiFetch<PluginEnvelope>(
    `/api/v1/plugins/${encodeURIComponent(pluginId)}`,
    buildInit('DELETE', options),
  );
}

export function startPluginRun(
  pluginId: string,
  input: PluginRunCreateInput,
  options?: PluginRequestOptions,
): Promise<PluginRunEnvelope> {
  return apiFetch<PluginRunEnvelope>(
    `/api/v1/plugins/${encodeURIComponent(pluginId)}/runs`,
    buildInit('POST', options, input),
  );
}

export function listPluginRuns(
  params?: { pluginId?: string; limit?: number; offset?: number },
  options?: PluginRequestOptions,
): Promise<PaginatedResponse<PluginRunRecord>> {
  const search = new URLSearchParams();
  if (params?.pluginId) {
    search.set('pluginId', params.pluginId);
  }
  if (params?.limit !== undefined) {
    search.set('limit', String(params.limit));
  }
  if (params?.offset !== undefined) {
    search.set('offset', String(params.offset));
  }
  const query = search.toString();
  const url = query ? `/api/v1/plugins/runs?${query}` : '/api/v1/plugins/runs';
  return apiFetch<PaginatedResponse<PluginRunRecord>>(
    url,
    buildInit('GET', options),
  );
}

export function getPluginRun(
  runId: string,
  options?: PluginRequestOptions,
): Promise<PluginRunEnvelope> {
  return apiFetch<PluginRunEnvelope>(
    `/api/v1/plugins/runs/${encodeURIComponent(runId)}`,
    buildInit('GET', options),
  );
}

export function cancelPluginRun(
  runId: string,
  options?: PluginRequestOptions,
): Promise<PluginRunEnvelope> {
  return apiFetch<PluginRunEnvelope>(
    `/api/v1/plugins/runs/${encodeURIComponent(runId)}/cancel`,
    buildInit('POST', options),
  );
}

export function createPluginWorkerKey(
  pluginId: string,
  expiresInDays: number,
  options?: PluginRequestOptions,
): Promise<WorkerKeyIssued> {
  return apiFetch<WorkerKeyIssued>(
    `/api/v1/plugins/${encodeURIComponent(pluginId)}/worker-key`,
    buildInit('POST', options, { expiresInDays }),
  );
}

export function revokePluginWorkerKey(
  pluginId: string,
  options?: PluginRequestOptions,
): Promise<PluginEnvelope> {
  return apiFetch<PluginEnvelope>(
    `/api/v1/plugins/${encodeURIComponent(pluginId)}/worker-key`,
    buildInit('DELETE', options),
  );
}
