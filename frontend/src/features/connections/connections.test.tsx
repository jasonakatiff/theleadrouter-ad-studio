import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiRequestError } from '@adstudio/ui';
import {
  ConnectionStatusBadge,
  connectLeadRouter,
  deriveGoogleConnectionState,
  deriveLeadRouterConnectionState,
  deriveTikTokConnectionState,
  fetchGoogleConnection,
  fetchLeadRouterConnection,
  listTikTokConnections,
  saveLeadRouterDefault,
  selectGoogleConnection,
} from './index';

describe('features/connections slice', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('derives normalized connection states across Google, TikTok, and LeadRouter', () => {
    expect(deriveGoogleConnectionState({ connected: false })).toBe('disconnected');
    expect(
      deriveGoogleConnectionState({
        connected: true,
        customer_id: '1234567890',
        account_name: 'test-Google Account',
        connected_at: '2026-12-06T00:00:00Z',
      }),
    ).toBe('connected');

    expect(deriveTikTokConnectionState({ connected: false }, 2)).toBe('selection_required');
    expect(deriveTikTokConnectionState({ connected: false }, 0)).toBe('disconnected');
    expect(
      deriveTikTokConnectionState({
        connected: true,
        advertiser_id: '998877',
        account_name: 'test-TikTok Account',
        connected_at: '2026-12-06T00:00:00Z',
      }),
    ).toBe('connected');

    expect(deriveLeadRouterConnectionState(null)).toBe('disconnected');
    expect(
      deriveLeadRouterConnectionState({
        id: '11111111-1111-4111-8111-111111111111',
        accountType: 'partner',
        accountName: 'test-Partner',
        partnerId: '33333333-3333-4333-8333-333333333333',
        createdAt: '2026-12-06T00:00:00Z',
      }),
    ).toBe('connected');
  });

  it('propagates X-Workspace-ID headers and parses typed responses via apiFetch', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          connected: true,
          customer_id: '1234567890',
          account_name: 'test-Alpha Google',
          connected_at: '2026-12-06T00:00:00Z',
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );

    const google = await fetchGoogleConnection({ workspaceId: 'test-ws-alpha' });
    expect(google.connected).toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/google-ads/connection',
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({ 'X-Workspace-ID': 'test-ws-alpha' }),
      }),
    );

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          connections: [{ advertiser_id: '777', account_name: 'test-TikTok', selected: true }],
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );
    const tiktok = await listTikTokConnections({ workspaceId: 'test-ws-alpha' });
    expect(tiktok.connections).toHaveLength(1);

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: {
            id: '11111111-1111-4111-8111-111111111111',
            accountType: 'partner',
            accountName: 'test-Alpha Partner',
            partnerId: '33333333-3333-4333-8333-333333333333',
            createdAt: '2026-12-06T00:00:00Z',
          },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );
    const connected = await connectLeadRouter(
      { apiKey: 'lr_test_portal_key_12345', accountType: 'partner' },
      { workspaceId: 'test-ws-alpha' },
    );
    expect(connected.data?.accountName).toBe('test-Alpha Partner');

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ data: null }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    );
    const betaConn = await fetchLeadRouterConnection({ workspaceId: 'test-ws-beta' });
    expect(betaConn.data).toBeNull();

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          data: {
            connectionId: '11111111-1111-4111-8111-111111111111',
            resourceType: 'brand',
            resourceId: 'test-brand-1',
            campaign: {
              id: '22222222-2222-4222-8222-222222222222',
              name: 'test-Solar',
              offerName: 'test-Solar Offer',
              status: 'active',
              leadCount: 4,
            },
            updatedAt: '2026-12-06T00:00:00Z',
          },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );
    const saved = await saveLeadRouterDefault(
      'brand',
      'test-brand-1',
      {
        connectionId: '11111111-1111-4111-8111-111111111111',
        campaignId: '22222222-2222-4222-8222-222222222222',
      },
      { workspaceId: 'test-ws-alpha' },
    );
    expect(saved.data?.campaign.name).toBe('test-Solar');
  });

  it('surfaces canonical ApiRequestError when cross-workspace selection returns 404', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: 'NOT_FOUND',
            message: 'Google Ads account is not available for this user.',
            details: null,
          },
        }),
        { status: 404, headers: { 'content-type': 'application/json' } },
      ),
    );

    await expect(
      selectGoogleConnection('1234567890', { workspaceId: 'test-ws-beta' }),
    ).rejects.toBeInstanceOf(ApiRequestError);
  });

  it('renders ConnectionStatusBadge using @adstudio/ui StatusBadge tones', () => {
    const { rerender } = render(<ConnectionStatusBadge state="connected" />);
    expect(screen.getByText('Connected').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'success',
    );

    rerender(<ConnectionStatusBadge state="selection_required" />);
    expect(screen.getByText('Select account').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'warning',
    );

    rerender(<ConnectionStatusBadge state="expired" />);
    expect(screen.getByText('Token expired').closest('[data-tone]')).toHaveAttribute(
      'data-tone',
      'danger',
    );
  });
});
