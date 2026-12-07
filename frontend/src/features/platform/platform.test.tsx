import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InvalidStateTransitionError } from '@adstudio/contracts';
import { ApiRequestError } from '@adstudio/ui';
import {
  ApiKeyTable,
  InstallationStatusCard,
  WorkspaceConnectionsList,
  advanceInstallationSetup,
  createApiKey,
  fetchWorkspaceConnections,
  fetchWorkspaces,
  useApiKeyInventory,
  useWorkspaceDirectory,
} from './index';
import * as platformClient from './client';

function WorkspaceHookHarness({ token }: { token: string }) {
  const { workspaces, loading, error } = useWorkspaceDirectory({
    baseUrl: 'http://localhost:8000',
    token,
  });
  if (loading) {
    return <p>Loading workspaces</p>;
  }
  if (error) {
    return <p role="alert">{error}</p>;
  }
  return (
    <ul>
      {workspaces.map((ws) => (
        <li key={ws.id}>
          {ws.name} ({ws.role})
        </li>
      ))}
    </ul>
  );
}

function ApiKeyHookHarness({ token }: { token: string }) {
  const { keys, loading, error, revoke } = useApiKeyInventory({
    baseUrl: 'http://localhost:8000',
    token,
  });
  if (loading) {
    return <p>Loading keys</p>;
  }
  if (error) {
    return <p role="alert">{error}</p>;
  }
  return <ApiKeyTable keys={keys} onRevoke={(id) => void revoke(id)} />;
}

describe('platform feature slice', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('re-exports browser-safe client entry from index front door', () => {
    expect(platformClient.fetchWorkspaces).toBe(fetchWorkspaces);
    expect(platformClient.WorkspaceConnectionsList).toBe(WorkspaceConnectionsList);
    expect(platformClient.ApiKeyTable).toBe(ApiKeyTable);
    expect(platformClient.InstallationStatusCard).toBe(InstallationStatusCard);
  });

  it('fetches workspaces and workspace-scoped connections with X-Workspace-ID header', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: [
            {
              id: 'test-ws-1',
              name: 'test-Primary Workspace',
              role: 'admin',
              created_at: '2026-09-08T00:00:00Z',
            },
          ],
          pagination: { total: 1, limit: 50, offset: 0, hasMore: false },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );

    const list = await fetchWorkspaces({
      baseUrl: 'http://localhost:8000',
      token: 'test-jwt',
    });
    expect(list.data[0]?.name).toBe('test-Primary Workspace');

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: [
            {
              id: 'test-acct-1',
              workspace_id: 'test-ws-1',
              provider: 'meta',
              external_account_id: 'act_123',
              account_name: 'test-Meta Ad Account',
              can_sync: true,
              state: 'connected',
              created_at: '2026-09-08T00:00:00Z',
            },
          ],
          pagination: { total: 1, limit: 50, offset: 0, hasMore: false },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );

    const connections = await fetchWorkspaceConnections('test-ws-1', {
      baseUrl: 'http://localhost:8000',
      token: 'test-jwt',
    });
    expect(connections.data[0]?.external_account_id).toBe('act_123');
    const [, init] = fetchMock.mock.calls[1] as [string, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(headers['X-Workspace-ID']).toBe('test-ws-1');
    expect(headers.Authorization).toBe('Bearer test-jwt');
  });

  it('validates installation setup state transitions before sending PATCH requests', async () => {
    await expect(
      advanceInstallationSetup('complete', 'pending', 'welcome', {
        baseUrl: 'http://localhost:8000',
        token: 'test-jwt',
      }),
    ).rejects.toBeInstanceOf(InvalidStateTransitionError);
    expect(fetchMock).not.toHaveBeenCalled();

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          initialized: true,
          setup_required: false,
          status: 'deferred',
          step: 'providers',
          can_manage: true,
          capabilities: { image_generation: false, copy_generation: true },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );

    const updated = await advanceInstallationSetup('in_progress', 'deferred', 'providers', {
      baseUrl: 'http://localhost:8000',
      token: 'test-jwt',
    });
    expect(updated.status).toBe('deferred');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('surfaces canonical ApiRequestError on non-OK API key creation responses', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: 'FORBIDDEN',
            message: 'Administrator access is required for diagnostics keys',
            details: null,
          },
        }),
        { status: 403, headers: { 'content-type': 'application/json' } },
      ),
    );

    await expect(
      createApiKey(
        { name: 'test-diag-key', access: 'telemetry', expiresInDays: 30 },
        { baseUrl: 'http://localhost:8000', token: 'test-jwt' },
      ),
    ).rejects.toBeInstanceOf(ApiRequestError);
  });

  it('renders workspace connections, installation status, and API key hooks with StatusBadge', async () => {
    render(
      <div>
        <WorkspaceConnectionsList
          connections={[
            {
              id: 'test-conn-1',
              workspace_id: 'test-ws-1',
              provider: 'meta',
              external_account_id: 'act_999',
              account_name: 'test-Solar Leads',
              can_sync: true,
              state: 'connected',
              created_at: '2026-09-08T00:00:00Z',
            },
          ]}
        />
        <InstallationStatusCard
          installation={{
            initialized: true,
            setup_required: false,
            status: 'complete',
            step: 'create',
            can_manage: true,
            capabilities: { image_generation: true, copy_generation: false },
          }}
        />
      </div>,
    );

    expect(screen.getByText('test-Solar Leads')).toBeInTheDocument();
    expect(screen.getByText('Connected').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'success',
    );
    expect(screen.getByText('Complete').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'success',
    );

    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            data: [
              {
                id: 'test-ws-hook',
                name: 'test-Hook Workspace',
                role: 'buyer',
                created_at: '2026-09-08T00:00:00Z',
              },
            ],
            pagination: { total: 1, limit: 50, offset: 0, hasMore: false },
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            data: [
              {
                id: 'test-key-1',
                name: 'test-Agent Reader',
                prefix: 'bw_live_abcd1234',
                scopes: ['platform:read'],
                createdAt: '2026-09-08T00:00:00Z',
                lastUsedAt: null,
                expiresAt: '2099-01-01T00:00:00Z',
                revokedAt: null,
              },
            ],
            pagination: { total: 1, limit: 50, offset: 0, hasMore: false },
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            data: {
              id: 'test-key-1',
              name: 'test-Agent Reader',
              prefix: 'bw_live_abcd1234',
              scopes: ['platform:read'],
              createdAt: '2026-09-08T00:00:00Z',
              lastUsedAt: null,
              expiresAt: '2099-01-01T00:00:00Z',
              revokedAt: '2026-09-09T00:00:00Z',
            },
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      );

    render(
      <div>
        <WorkspaceHookHarness token="test-jwt" />
        <ApiKeyHookHarness token="test-jwt" />
      </div>,
    );

    await waitFor(() => {
      expect(screen.getByText('test-Hook Workspace (buyer)')).toBeInTheDocument();
      expect(screen.getByText('test-Agent Reader')).toBeInTheDocument();
    });
    expect(screen.getByText('Active').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'success',
    );

    fireEvent.click(screen.getByRole('button', { name: 'Revoke test-Agent Reader' }));
    await waitFor(() => {
      expect(screen.getByText('Revoked').closest('[data-tone]')).toHaveAttribute(
        'data-tone',
        'danger',
      );
    });
  });
});
