import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { InvalidStateTransitionError } from '@adstudio/contracts';
import {
  PLUGIN_RUN_MACHINE,
  PluginEnabledBadge,
  PluginRunStatusBadge,
  applyOptimisticCancel,
  assertPluginRunTransition,
  canCancelPluginRun,
  canClaimPluginRun,
  cancelPluginRun,
  installPlugin,
  isPendingPluginRun,
  listPlugins,
  startPluginRun,
  type PluginDocument,
  type PluginRunRecord,
} from './index';

const SAMPLE_DOC: PluginDocument = {
  schemaVersion: 1,
  slug: 'test-hook-pack',
  name: 'test-Hook Pack',
  version: '1.0.0',
  description: 'test-Generate a reusable creative brief.',
  category: 'prompts',
  execution: 'service',
  inputs: [{ name: 'product', label: 'Product', kind: 'text', required: true, default: null }],
  configFields: [{ name: 'voice', label: 'Voice', kind: 'text', required: false, default: 'Direct' }],
  template: null,
};

function makeRun(status: PluginRunRecord['status']): PluginRunRecord {
  return {
    id: 'test-run-1',
    pluginId: 'test-plugin-1',
    pluginName: 'test-Hook Pack',
    pluginVersion: '1.0.0',
    packageDigest: 'digest-1',
    status,
    inputs: { product: 'test-Coffee' },
    configuration: { voice: 'Direct' },
    output: null,
    error: null,
    createdAt: '2026-12-06T00:00:00Z',
    completedAt: null,
    expiresAt: '2026-12-06T01:00:00Z',
  };
}

describe('features/plugins slice', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('enforces PLUGIN_RUN_MACHINE transitions and optimistic cancel guards', () => {
    expect(PLUGIN_RUN_MACHINE.canTransition('queued', 'running')).toBe(true);
    expect(PLUGIN_RUN_MACHINE.canTransition('running', 'succeeded')).toBe(true);
    expect(PLUGIN_RUN_MACHINE.canTransition('running', 'failed')).toBe(true);
    expect(PLUGIN_RUN_MACHINE.canTransition('running', 'expired')).toBe(true);
    expect(PLUGIN_RUN_MACHINE.canTransition('queued', 'succeeded')).toBe(false);

    expect(isPendingPluginRun('queued')).toBe(true);
    expect(isPendingPluginRun('running')).toBe(true);
    expect(isPendingPluginRun('succeeded')).toBe(false);

    expect(canClaimPluginRun('queued')).toBe(true);
    expect(canClaimPluginRun('running')).toBe(false);
    expect(canCancelPluginRun('queued')).toBe(true);
    expect(canCancelPluginRun('running')).toBe(true);
    expect(canCancelPluginRun('succeeded')).toBe(false);

    const cancelled = applyOptimisticCancel(makeRun('running'), '2026-12-06T00:05:00Z');
    expect(cancelled.status).toBe('cancelled');
    expect(cancelled.completedAt).toBe('2026-12-06T00:05:00Z');

    expect(() => applyOptimisticCancel(makeRun('succeeded'), '2026-12-06T00:05:00Z')).toThrow(
      InvalidStateTransitionError,
    );
    expect(() => assertPluginRunTransition('cancelled', 'running')).toThrow(
      InvalidStateTransitionError,
    );
  });

  it('sends workspace-scoped requests via apiFetch for plugin CRUD and runs', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: [],
          pagination: { total: 0, limit: 50, offset: 0, hasMore: false },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );
    const empty = await listPlugins({ limit: 50 }, { workspaceId: 'test-ws-beta' });
    expect(empty.data).toEqual([]);
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/plugins?limit=50',
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({ 'X-Workspace-ID': 'test-ws-beta' }),
      }),
    );

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: {
            id: 'test-plugin-1',
            document: SAMPLE_DOC,
            packageDigest: 'digest-1',
            enabled: true,
            configuration: { voice: 'Direct' },
            workerKeyPrefix: null,
            workerKeyExpiresAt: null,
            workerLastSeenAt: null,
            createdAt: '2026-12-06T00:00:00Z',
            updatedAt: '2026-12-06T00:00:00Z',
          },
        }),
        { status: 201, headers: { 'content-type': 'application/json' } },
      ),
    );
    const installed = await installPlugin(SAMPLE_DOC, { workspaceId: 'test-ws-alpha' });
    expect(installed.data.id).toBe('test-plugin-1');

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ data: makeRun('queued') }), {
        status: 202,
        headers: { 'content-type': 'application/json' },
      }),
    );
    const started = await startPluginRun(
      'test-plugin-1',
      { requestId: 'req-1', inputs: { product: 'test-Coffee' } },
      { workspaceId: 'test-ws-alpha' },
    );
    expect(started.data.status).toBe('queued');

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ data: makeRun('cancelled') }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    );
    const cancelledRes = await cancelPluginRun('test-run-1', { workspaceId: 'test-ws-alpha' });
    expect(cancelledRes.data.status).toBe('cancelled');
  });

  it('renders PluginRunStatusBadge and PluginEnabledBadge tones consistently', () => {
    const { rerender } = render(<PluginRunStatusBadge status="queued" />);
    expect(screen.getByText('Queued').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'warning',
    );

    rerender(<PluginRunStatusBadge status="running" />);
    expect(screen.getByText('Running').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'info',
    );

    rerender(<PluginRunStatusBadge status="succeeded" />);
    expect(screen.getByText('Succeeded').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'success',
    );

    rerender(<PluginRunStatusBadge status="expired" />);
    expect(screen.getByText('Expired').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'danger',
    );

    rerender(<PluginEnabledBadge enabled={true} />);
    expect(screen.getByText('Enabled').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'success',
    );

    rerender(<PluginEnabledBadge enabled={false} />);
    expect(screen.getByText('Disabled').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'neutral',
    );
  });
});
