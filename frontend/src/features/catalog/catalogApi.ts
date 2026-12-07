import { ApiRequestError, apiFetch } from '@adstudio/ui';
import type {
  CatalogBrand,
  CatalogBrandInput,
  CatalogProduct,
  CatalogProductCreateInput,
  CatalogProductUpdateInput,
  CustomerProfile,
  CustomerProfileInput,
} from './types';

const API_BASE =
  (import.meta.env.VITE_API_URL as string | undefined) || 'http://localhost:8000/api/v1';

interface RefreshTokenPayload {
  access_token: string;
  refresh_token?: string;
}

let inflightRefresh: Promise<string> | null = null;

function readStorage(key: string): string | null {
  if (typeof localStorage === 'undefined' || typeof localStorage.getItem !== 'function') {
    return null;
  }
  return localStorage.getItem(key);
}

function buildHeaders(extra?: HeadersInit, tokenOverride?: string | null): Headers {
  const headers = new Headers(extra);
  const token = tokenOverride ?? readStorage('accessToken');
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const workspaceId = readStorage('activeWorkspaceId');
  if (workspaceId && !headers.has('X-Workspace-ID')) {
    headers.set('X-Workspace-ID', workspaceId);
  }
  return headers;
}

async function refreshAccessToken(): Promise<string> {
  if (inflightRefresh) {
    return inflightRefresh;
  }
  inflightRefresh = (async () => {
    const refreshToken = readStorage('refreshToken');
    if (!refreshToken) {
      throw new ApiRequestError('No refresh token available', 401, 'UNAUTHORIZED', null);
    }
    const payload = await apiFetch<RefreshTokenPayload>(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    localStorage.setItem('accessToken', payload.access_token);
    if (payload.refresh_token) {
      localStorage.setItem('refreshToken', payload.refresh_token);
    }
    return payload.access_token;
  })();

  try {
    return await inflightRefresh;
  } finally {
    inflightRefresh = null;
  }
}

async function catalogFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  try {
    return await apiFetch<T>(url, {
      ...init,
      headers: buildHeaders(init?.headers),
    });
  } catch (err) {
    if (err instanceof ApiRequestError && err.status === 401 && readStorage('refreshToken')) {
      const freshToken = await refreshAccessToken();
      return apiFetch<T>(url, {
        ...init,
        headers: buildHeaders(init?.headers, freshToken),
      });
    }
    throw err;
  }
}

export function listBrands(): Promise<CatalogBrand[]> {
  return catalogFetch<CatalogBrand[]>('/brands');
}

export function createBrand(input: CatalogBrandInput): Promise<CatalogBrand> {
  return catalogFetch<CatalogBrand>('/brands', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
}

export function updateBrand(brandId: string, input: CatalogBrandInput): Promise<CatalogBrand> {
  return catalogFetch<CatalogBrand>(`/brands/${encodeURIComponent(brandId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
}

export function deleteBrand(brandId: string): Promise<{ success: boolean }> {
  return catalogFetch<{ success: boolean }>(`/brands/${encodeURIComponent(brandId)}`, {
    method: 'DELETE',
  });
}

export function listProducts(): Promise<CatalogProduct[]> {
  return catalogFetch<CatalogProduct[]>('/products');
}

export function getProduct(productId: string): Promise<CatalogProduct> {
  return catalogFetch<CatalogProduct>(`/products/${encodeURIComponent(productId)}`);
}

export function createProduct(input: CatalogProductCreateInput): Promise<CatalogProduct> {
  return catalogFetch<CatalogProduct>('/products/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
}

export function updateProduct(
  productId: string,
  input: CatalogProductUpdateInput,
): Promise<CatalogProduct> {
  return catalogFetch<CatalogProduct>(`/products/${encodeURIComponent(productId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
}

export function deleteProduct(productId: string): Promise<{ message: string }> {
  return catalogFetch<{ message: string }>(`/products/${encodeURIComponent(productId)}`, {
    method: 'DELETE',
  });
}

export function listProfiles(): Promise<CustomerProfile[]> {
  return catalogFetch<CustomerProfile[]>('/profiles');
}

export function createProfile(input: CustomerProfileInput): Promise<CustomerProfile> {
  return catalogFetch<CustomerProfile>('/profiles', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
}

export function updateProfile(
  profileId: string,
  input: CustomerProfileInput,
): Promise<{ success: boolean }> {
  return catalogFetch<{ success: boolean }>(`/profiles/${encodeURIComponent(profileId)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
}

export function deleteProfile(profileId: string): Promise<{ success: boolean }> {
  return catalogFetch<{ success: boolean }>(`/profiles/${encodeURIComponent(profileId)}`, {
    method: 'DELETE',
  });
}
