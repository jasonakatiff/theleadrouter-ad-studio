import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../context/ToastContext';
import { ResearchPage } from './client';
import { filterAdsByBlacklists } from './index';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('research feature slice', () => {
  const fetchMock = vi.fn();
  const storage = new Map<string, string>();

  beforeEach(() => {
    storage.clear();
    storage.set('accessToken', 'test-research-jwt');
    storage.set('activeWorkspaceId', 'test-ws-alpha');

    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('localStorage', {
      getItem: vi.fn((key: string) => storage.get(key) ?? null),
      setItem: vi.fn((key: string, value: string) => {
        storage.set(key, value);
      }),
      removeItem: vi.fn((key: string) => {
        storage.delete(key);
      }),
      clear: vi.fn(() => {
        storage.clear();
      }),
    });
    fetchMock.mockReset();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('filters ads against page and keyword blacklists case-insensitively', () => {
    const filtered = filterAdsByBlacklists(
      [
        {
          id: 'test-ad-1',
          brand_name: 'test-Blocked Brand',
          headline: 'Clean headline',
          ad_copy: 'Clean copy',
          cta_text: 'Learn More',
          platform: 'facebook',
          ad_link: 'https://www.facebook.com/ads/library/?id=1',
        },
        {
          id: 'test-ad-2',
          brand_name: 'test-Allowed Brand',
          headline: 'Contains ForbiddenTerm Offer',
          ad_copy: 'Clean copy',
          cta_text: 'Shop Now',
          platform: 'facebook',
          ad_link: 'https://www.facebook.com/ads/library/?id=2',
        },
        {
          id: 'test-ad-3',
          brand_name: 'test-Allowed Brand',
          headline: 'Scale Winning Campaigns',
          ad_copy: 'Verified creative analytics',
          cta_text: 'Sign Up',
          platform: 'facebook',
          ad_link: 'https://www.facebook.com/ads/library/?id=3',
        },
      ],
      [{ id: 'bl-1', page_name: 'test-blocked brand', reason: null, created_at: '2026-12-06T00:00:00Z' }],
      [{ id: 'kw-1', keyword: 'forbiddenterm', reason: null, created_at: '2026-12-06T00:00:00Z' }],
    );

    expect(filtered).toHaveLength(1);
    expect(filtered[0]?.id).toBe('test-ad-3');
  });

  it('renders verticals, creates a vertical, views aggregated ads, and deletes a saved search via confirmation modal', async () => {
    const verticals = [
      {
        id: 'test-vert-1',
        name: 'test-Fitness Coaching',
        description: 'Strength and nutrition offers',
        created_at: '2026-12-06T00:00:00Z',
      },
    ];

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';

      if (url.includes('/research/verticals') && method === 'GET' && !url.includes('/aggregated-ads')) {
        return jsonResponse(verticals);
      }
      if (url.includes('/research/verticals') && method === 'POST') {
        const created = {
          id: 'test-vert-2',
          name: 'test-Legal Intake',
          description: 'Tort campaigns',
          created_at: '2026-12-06T00:00:00Z',
        };
        verticals.push(created);
        return jsonResponse(created);
      }
      if (url.includes('/research/rate-limit')) {
        return jsonResponse({
          limit: 200,
          used: 12,
          remaining: 188,
          reset_in_seconds: 900,
          window_minutes: 59,
        });
      }
      if (url.includes('/research/blacklist')) {
        return jsonResponse([]);
      }
      if (url.includes('/research/keyword-blacklist')) {
        return jsonResponse([]);
      }
      if (url.includes('/research/saved-searches') && method === 'GET') {
        return jsonResponse([
          {
            id: 'test-search-1',
            query: 'kettlebell',
            country: 'US',
            negative_keywords: ['free'],
            vertical_id: 'test-vert-1',
            search_type: 'one_time',
            is_active: true,
            created_at: '2026-12-06T00:00:00Z',
            ads_requested: 100,
            ads_returned: 1,
            ads_new: 1,
            ads_duplicate: 0,
            ads: [
              {
                id: 'test-ad-1',
                brand_name: 'test-Iron Club',
                headline: 'Build Strength Fast',
                ad_copy: 'Structured 12-week kettlebell program',
                cta_text: 'Learn More',
                platform: 'facebook',
                ad_link: 'https://www.facebook.com/ads/library/?id=101',
                created_at: '2026-12-06T00:00:00Z',
              },
            ],
          },
        ]);
      }
      if (url.includes('/research/saved-searches/test-search-1') && method === 'DELETE') {
        return jsonResponse({ message: 'Search deleted' });
      }
      if (url.includes('/aggregated-ads')) {
        return jsonResponse([
          {
            page_name: 'test-Iron Club',
            page_id: 'test-page-1',
            total_ads: 1,
            image_count: 1,
            video_count: 0,
            carousel_count: 0,
          },
        ]);
      }
      return jsonResponse([]);
    });

    render(
      <MemoryRouter initialEntries={['/research']}>
        <ToastProvider>
          <ResearchPage />
        </ToastProvider>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('test-Fitness Coaching')).toBeInTheDocument();
    });

    // Open New Vertical modal and create a vertical
    fireEvent.click(screen.getByRole('button', { name: '+ New Vertical' }));
    fireEvent.change(screen.getByPlaceholderText(/Vertical name/i), {
      target: { value: 'test-Legal Intake' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));

    await waitFor(() => {
      expect(screen.getByText('test-Legal Intake')).toBeInTheDocument();
    });

    // Select Fitness Coaching vertical -> loads Aggregated Ads view
    fireEvent.click(screen.getByText('test-Fitness Coaching'));

    await waitFor(() => {
      expect(screen.getByText('test-Iron Club')).toBeInTheDocument();
    });

    // Switch to Search & History subtab
    fireEvent.click(screen.getByRole('button', { name: 'Search & History' }));

    await waitFor(() => {
      expect(screen.getByText(/"kettlebell" in US/)).toBeInTheDocument();
    });

    // Click Delete -> opens custom ConfirmationModal (never window.confirm)
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByRole('heading', { name: 'Delete Saved Search' }),
    ).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete Search' }));

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(
          ([u, opts]) =>
            String(u).includes('/research/saved-searches/test-search-1') &&
            (opts as RequestInit | undefined)?.method === 'DELETE',
        ),
      ).toBe(true);
    });
  });
});
