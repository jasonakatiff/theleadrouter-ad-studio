import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiRequestError } from '@adstudio/ui';
import {
  createBrand,
  createProduct,
  createProfile,
  deleteBrand,
  deleteProfile,
  listBrands,
  listProfiles,
  updateBrand,
  useCatalog,
} from './client';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('catalog feature slice', () => {
  const fetchMock = vi.fn();
  const storage = new Map<string, string>();

  beforeEach(() => {
    storage.clear();
    storage.set('accessToken', 'test-catalog-jwt');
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

  it('attaches Bearer token and X-Workspace-ID headers on catalog requests', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse([
        {
          id: 'test-brand-1',
          name: 'test-Alpha Brand',
          logo: null,
          voice: 'Concise',
          colors: { primary: '#112233', secondary: '#445566', highlight: '#778899' },
          created_at: '2026-12-06T00:00:00Z',
          updated_at: '2026-12-06T00:00:00Z',
          products: [],
          profileIds: [],
        },
      ]),
    );

    const brands = await listBrands();
    expect(brands).toHaveLength(1);
    expect(brands[0]?.name).toBe('test-Alpha Brand');

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/brands$/);
    const headers = new Headers(init.headers);
    expect(headers.get('Authorization')).toBe('Bearer test-catalog-jwt');
    expect(headers.get('X-Workspace-ID')).toBe('test-ws-alpha');
  });

  it('executes typed brand, product, and customer profile CRUD operations', async () => {
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          id: 'test-profile-1',
          name: 'test-Buyer Persona',
          demographics: '30-45',
          painPoints: 'High CPA',
          goals: 'Lower CAC',
          created_at: '2026-12-06T00:00:00Z',
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 'test-brand-1',
          name: 'test-Brand One',
          logo: null,
          voice: 'Clear',
          colors: { primary: '#111111', secondary: '#222222', highlight: '#333333' },
          created_at: '2026-12-06T00:00:00Z',
          updated_at: '2026-12-06T00:00:00Z',
          products: [],
          profileIds: ['test-profile-1'],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 'test-prod-1',
          brand_id: 'test-brand-1',
          name: 'test-Product One',
          description: 'Core offer',
          product_shots: [],
          default_url: 'https://example.com',
          created_at: '2026-12-06T00:00:00Z',
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 'test-brand-1',
          name: 'test-Brand One Updated',
          logo: null,
          voice: 'Clear',
          colors: { primary: '#111111', secondary: '#222222', highlight: '#333333' },
          created_at: '2026-12-06T00:00:00Z',
          updated_at: '2026-12-06T00:00:00Z',
          products: [],
          profileIds: ['test-profile-1'],
        }),
      )
      .mockResolvedValueOnce(jsonResponse([{ id: 'test-profile-1', name: 'test-Buyer Persona', demographics: '30-45', painPoints: 'High CPA', goals: 'Lower CAC', created_at: '2026-12-06T00:00:00Z' }]))
      .mockResolvedValueOnce(jsonResponse({ success: true }))
      .mockResolvedValueOnce(jsonResponse({ success: true }));

    const profile = await createProfile({
      name: 'test-Buyer Persona',
      demographics: '30-45',
      painPoints: 'High CPA',
      goals: 'Lower CAC',
    });
    expect(profile.id).toBe('test-profile-1');

    const brand = await createBrand({
      name: 'test-Brand One',
      colors: { primary: '#111111', secondary: '#222222', highlight: '#333333' },
      products: [],
      profileIds: [profile.id],
    });
    expect(brand.profileIds).toEqual(['test-profile-1']);

    const product = await createProduct({
      brand_id: brand.id,
      name: 'test-Product One',
      description: 'Core offer',
      default_url: 'https://example.com',
    });
    expect(product.brand_id).toBe('test-brand-1');

    const updated = await updateBrand(brand.id, {
      name: 'test-Brand One Updated',
      colors: { primary: '#111111', secondary: '#222222', highlight: '#333333' },
      products: [],
      profileIds: [profile.id],
    });
    expect(updated.name).toBe('test-Brand One Updated');

    const profiles = await listProfiles();
    expect(profiles).toHaveLength(1);

    await expect(deleteProfile(profile.id)).resolves.toEqual({ success: true });
    await expect(deleteBrand(brand.id)).resolves.toEqual({ success: true });
  });

  it('throws ApiRequestError on non-ok HTML gateway failure', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response('<html><body>502 Bad Gateway</body></html>', {
        status: 502,
        headers: { 'content-type': 'text/html' },
      }),
    );

    await expect(listBrands()).rejects.toBeInstanceOf(ApiRequestError);
  });

  it('useCatalog hook loads catalog state and refreshes after mutations', async () => {
    function Harness() {
      const { brands, profiles, loading, addBrand } = useCatalog();
      if (loading) {
        return <div>Loading catalog</div>;
      }
      return (
        <div>
          <span data-testid="brand-count">{brands.length}</span>
          <span data-testid="profile-count">{profiles.length}</span>
          {brands.map((b) => (
            <span key={b.id}>{b.name}</span>
          ))}
          <button
            type="button"
            onClick={() =>
              void addBrand({
                name: 'test-Hook Brand',
                colors: { primary: '#000000', secondary: '#111111', highlight: '#222222' },
                products: [],
                profileIds: [],
              })
            }
          >
            Add Brand
          </button>
        </div>
      );
    }

    fetchMock
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(
        jsonResponse([
          {
            id: 'test-prof-1',
            name: 'test-Persona',
            demographics: '',
            painPoints: '',
            goals: '',
            created_at: '2026-12-06T00:00:00Z',
          },
        ]),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: 'test-brand-hook',
          name: 'test-Hook Brand',
          logo: null,
          voice: null,
          colors: { primary: '#000000', secondary: '#111111', highlight: '#222222' },
          created_at: '2026-12-06T00:00:00Z',
          updated_at: '2026-12-06T00:00:00Z',
          products: [],
          profileIds: [],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse([
          {
            id: 'test-brand-hook',
            name: 'test-Hook Brand',
            logo: null,
            voice: null,
            colors: { primary: '#000000', secondary: '#111111', highlight: '#222222' },
            created_at: '2026-12-06T00:00:00Z',
            updated_at: '2026-12-06T00:00:00Z',
            products: [],
            profileIds: [],
          },
        ]),
      )
      .mockResolvedValueOnce(jsonResponse([]));

    render(<Harness />);

    await waitFor(() => {
      expect(screen.getByTestId('brand-count')).toHaveTextContent('0');
    });
    expect(screen.getByTestId('profile-count')).toHaveTextContent('1');

    fireEvent.click(screen.getByRole('button', { name: 'Add Brand' }));

    await waitFor(() => {
      expect(screen.getByText('test-Hook Brand')).toBeInTheDocument();
    });
  });
});
