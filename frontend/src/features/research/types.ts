export type SearchType = 'one_time' | 'scheduled_daily' | 'scheduled_weekly';
export type ResearchTab = 'verticals' | 'vertical-detail' | 'ads' | 'saved-searches';
export type VerticalSubTab = 'aggregated' | 'search';

export interface ResearchCountry {
  code: string;
  name: string;
}

export interface LimitOption {
  value: number;
  label: string;
  apiCalls: number;
}

export interface Vertical {
  id: string;
  name: string;
  description: string | null;
  created_at: string | null;
}

export interface RateLimitInfo {
  limit: number;
  used: number;
  remaining: number;
  reset_in_seconds: number;
  window_minutes: number;
}

export interface ApiUsageEntry {
  date: string;
  total_calls: number;
  total_returned: number;
  total_saved: number;
  search_count: number;
}

export interface BlacklistPageEntry {
  id: string;
  page_name: string;
  reason: string | null;
  created_at: string;
}

export interface BlacklistKeywordEntry {
  id: string;
  keyword: string;
  reason: string | null;
  created_at: string;
}

export interface ScrapedAdItem {
  id: string;
  brand_name?: string | null;
  headline?: string | null;
  ad_copy?: string | null;
  cta_text?: string | null;
  platform?: string;
  external_id?: string | null;
  ad_link: string;
  platforms?: string[] | null;
  start_date?: string | null;
  media_type?: string | null;
  seen_count?: number;
  first_seen?: string | null;
  last_seen?: string | null;
  search_id?: string | null;
  created_at?: string;
}

export interface SavedSearchItem {
  id: string;
  query: string;
  country: string | null;
  negative_keywords?: string[] | null;
  vertical_id?: string | null;
  search_type: SearchType | string;
  schedule_config?: Record<string, unknown> | null;
  is_active?: boolean;
  last_run?: string | null;
  created_at: string;
  ads: ScrapedAdItem[];
  ads_requested?: number | null;
  ads_returned?: number | null;
  ads_new?: number | null;
  ads_duplicate?: number | null;
}

export interface AggregatedPageSummary {
  page_name: string;
  page_id: string;
  total_ads: number;
  image_count: number;
  video_count: number;
  carousel_count: number;
}

export interface AdSearchPayload {
  query: string;
  platform: string;
  limit: number;
  country: string;
  offset: number;
  exclude_ids: string[];
  negative_keywords: string[];
  vertical_id: string | null;
  search_type: SearchType | string;
  schedule_config: Record<string, unknown> | null;
}

export interface SearchAndSaveResponse {
  search_id: string;
  query: string;
  country: string | null;
  ads_count: number;
}

export interface FacebookPageSummary {
  id: string;
  page_name: string;
  page_url: string | null;
  total_ads: number;
  vertical_id: string | null;
  vertical_name: string | null;
  first_seen: string | null;
  last_seen: string | null;
}

export interface BrandScrapeSummary {
  id: string;
  brand_name: string;
  page_id: string;
  page_name: string | null;
  page_url: string;
  total_ads: number;
  media_downloaded: number;
  status: string;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export const COUNTRIES: readonly ResearchCountry[] = [
  { code: 'US', name: 'United States' },
  { code: 'GB', name: 'United Kingdom' },
  { code: 'DE', name: 'Germany' },
  { code: 'FR', name: 'France' },
  { code: 'CA', name: 'Canada' },
  { code: 'AU', name: 'Australia' },
];

export const LIMIT_OPTIONS: readonly LimitOption[] = [
  { value: 100, label: '100 ads', apiCalls: 1 },
  { value: 300, label: '300 ads', apiCalls: 3 },
  { value: 500, label: '500 ads', apiCalls: 5 },
  { value: 1000, label: '1,000 ads', apiCalls: 10 },
  { value: 2000, label: '2,000 ads', apiCalls: 20 },
  { value: 5000, label: '5,000 ads', apiCalls: 50 },
  { value: 10000, label: '10,000 ads', apiCalls: 100 },
];
