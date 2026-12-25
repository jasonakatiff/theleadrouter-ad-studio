import { useCallback, useEffect, useState } from 'react';
import {
  fetchApiKeys,
  fetchInstallationStatus,
  fetchWorkspaces,
  revokeApiKey,
} from './api';
import type {
  ApiKeyRecord,
  InstallationStatusPayload,
  PlatformPaginationMeta,
  PlatformRequestOptions,
  WorkspaceSummary,
} from './types';

export interface WorkspaceDirectoryState {
  workspaces: WorkspaceSummary[];
  pagination: PlatformPaginationMeta | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

export function useWorkspaceDirectory(
  options?: PlatformRequestOptions,
): WorkspaceDirectoryState {
  const baseUrl = options?.baseUrl;
  const token = options?.token;
  const [workspaces, setWorkspaces] = useState<WorkspaceSummary[]>([]);
  const [pagination, setPagination] = useState<PlatformPaginationMeta | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState<number>(0);

  const reload = useCallback(() => {
    setRevision((prev) => prev + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    void fetchWorkspaces({ baseUrl, token, signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) {
          return;
        }
        setWorkspaces(result.data);
        setPagination(result.pagination);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(err instanceof Error ? err.message : 'Unable to load workspaces.');
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [baseUrl, token, revision]);

  return { workspaces, pagination, loading, error, reload };
}

export interface ApiKeyInventoryState {
  keys: ApiKeyRecord[];
  pagination: PlatformPaginationMeta | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
  revoke: (keyId: string) => Promise<void>;
}

export function useApiKeyInventory(options?: PlatformRequestOptions): ApiKeyInventoryState {
  const baseUrl = options?.baseUrl;
  const token = options?.token;
  const [keys, setKeys] = useState<ApiKeyRecord[]>([]);
  const [pagination, setPagination] = useState<PlatformPaginationMeta | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState<number>(0);

  const reload = useCallback(() => {
    setRevision((prev) => prev + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    void fetchApiKeys({ baseUrl, token, signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) {
          return;
        }
        setKeys(result.data);
        setPagination(result.pagination);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(err instanceof Error ? err.message : 'Unable to load API keys.');
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [baseUrl, token, revision]);

  const revoke = useCallback(
    async (keyId: string) => {
      const updated = await revokeApiKey(keyId, { baseUrl, token });
      setKeys((prev) =>
        prev.map((entry) => (entry.id === keyId ? updated.data : entry)),
      );
    },
    [baseUrl, token],
  );

  return { keys, pagination, loading, error, reload, revoke };
}

export interface InstallationReadinessState {
  installation: InstallationStatusPayload | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

export function useInstallationReadiness(
  options?: PlatformRequestOptions,
): InstallationReadinessState {
  const baseUrl = options?.baseUrl;
  const token = options?.token;
  const [installation, setInstallation] = useState<InstallationStatusPayload | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState<number>(0);

  const reload = useCallback(() => {
    setRevision((prev) => prev + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    void fetchInstallationStatus({ baseUrl, token, signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) {
          return;
        }
        setInstallation(result);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(err instanceof Error ? err.message : 'Unable to load installation status.');
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [baseUrl, token, revision]);

  return { installation, loading, error, reload };
}
