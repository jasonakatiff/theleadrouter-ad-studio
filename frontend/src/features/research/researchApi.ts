import { ApiRequestError, apiFetch } from '@adstudio/ui';
import type {
  AdSearchPayload,
  AggregatedPageSummary,
  ApiUsageEntry,
  BlacklistKeywordEntry,
  BlacklistPageEntry,
  BrandScrapeSummary,
  FacebookPageSummary,
  RateLimitInfo,
  SavedSearchItem,
  ScrapedAdItem,
  SearchAndSaveResponse,
  Vertical,
} from './types';

const API_BASE =
  (import.meta.env.VITE_API_URL as string | undefined) || 'http://localhost:8000/api/v1';
const RESEARCH_URL = `${API_BASE}/research`;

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

async function researchFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${RESEARCH_URL}${path}`;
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

function buildQuery(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '') {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : '';
}

export function filterAdsByBlacklists(
  ads: readonly ScrapedAdItem[],
  pageBlacklist: readonly BlacklistPageEntry[],
  keywordBlacklist: readonly BlacklistKeywordEntry[],
): ScrapedAdItem[] {
  const blockedPages = new Set(pageBlacklist.map((b) => b.page_name.toLowerCase()));
  const blockedKeywords = keywordBlacklist.map((k) => k.keyword.toLowerCase());

  return ads.filter((ad) => {
    const brandName = (ad.brand_name ?? '').toLowerCase();
    if (brandName && blockedPages.has(brandName)) {
      return false;
    }

    const bodyText = (ad.ad_copy ?? '').toLowerCase();
    const titleText = (ad.headline ?? '').toLowerCase();
    const captionText = (ad.cta_text ?? '').toLowerCase();

    for (const kw of blockedKeywords) {
      if (
        bodyText.includes(kw) ||
        titleText.includes(kw) ||
        captionText.includes(kw) ||
        brandName.includes(kw)
      ) {
        return false;
      }
    }
    return true;
  });
}

export function searchAndSave(payload: AdSearchPayload): Promise<SearchAndSaveResponse> {
  return researchFetch<SearchAndSaveResponse>('/search-and-save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function getSavedSearches(): Promise<SavedSearchItem[]> {
  return researchFetch<SavedSearchItem[]>('/saved-searches');
}

export function getSavedSearch(searchId: string): Promise<SavedSearchItem> {
  return researchFetch<SavedSearchItem>(`/saved-searches/${encodeURIComponent(searchId)}`);
}

export function deleteSavedSearch(searchId: string): Promise<{ message: string }> {
  return researchFetch<{ message: string }>(`/saved-searches/${encodeURIComponent(searchId)}`, {
    method: 'DELETE',
  });
}

export function getApiUsage(): Promise<ApiUsageEntry[]> {
  return researchFetch<ApiUsageEntry[]>('/api-usage');
}

export function getBlacklist(): Promise<BlacklistPageEntry[]> {
  return researchFetch<BlacklistPageEntry[]>('/blacklist');
}

export function addToBlacklist(
  pageName: string,
  reason: string | null = null,
): Promise<BlacklistPageEntry> {
  const qs = buildQuery({ page_name: pageName, reason });
  return researchFetch<BlacklistPageEntry>(`/blacklist${qs}`, { method: 'POST' });
}

export function removeFromBlacklist(blacklistId: string): Promise<{ message: string }> {
  return researchFetch<{ message: string }>(`/blacklist/${encodeURIComponent(blacklistId)}`, {
    method: 'DELETE',
  });
}

export function getKeywordBlacklist(): Promise<BlacklistKeywordEntry[]> {
  return researchFetch<BlacklistKeywordEntry[]>('/keyword-blacklist');
}

export function addToKeywordBlacklist(
  keyword: string,
  reason: string | null = null,
): Promise<BlacklistKeywordEntry> {
  const qs = buildQuery({ keyword, reason });
  return researchFetch<BlacklistKeywordEntry>(`/keyword-blacklist${qs}`, { method: 'POST' });
}

export function removeFromKeywordBlacklist(blacklistId: string): Promise<{ message: string }> {
  return researchFetch<{ message: string }>(
    `/keyword-blacklist/${encodeURIComponent(blacklistId)}`,
    { method: 'DELETE' },
  );
}

export function getRateLimit(): Promise<RateLimitInfo> {
  return researchFetch<RateLimitInfo>('/rate-limit');
}

export function getFacebookPages(
  limit = 50,
  offset = 0,
  sortBy = 'total_ads',
): Promise<FacebookPageSummary[]> {
  const qs = buildQuery({ limit, offset, sort_by: sortBy });
  return researchFetch<FacebookPageSummary[]>(`/facebook-pages${qs}`);
}

export function getVerticals(): Promise<Vertical[]> {
  return researchFetch<Vertical[]>('/verticals');
}

export function createVertical(
  name: string,
  description: string | null = null,
): Promise<Vertical> {
  const qs = buildQuery({ name, description });
  return researchFetch<Vertical>(`/verticals${qs}`, { method: 'POST' });
}

export function getVerticalAggregatedAds(verticalId: string): Promise<AggregatedPageSummary[]> {
  return researchFetch<AggregatedPageSummary[]>(
    `/verticals/${encodeURIComponent(verticalId)}/aggregated-ads`,
  );
}

export function getVerticalPageAds(verticalId: string, pageId: string): Promise<ScrapedAdItem[]> {
  return researchFetch<ScrapedAdItem[]>(
    `/verticals/${encodeURIComponent(verticalId)}/pages/${encodeURIComponent(pageId)}/ads`,
  );
}

export function getBrandScrapes(): Promise<BrandScrapeSummary[]> {
  return researchFetch<BrandScrapeSummary[]>('/brand-scrapes');
}
