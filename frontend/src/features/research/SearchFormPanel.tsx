import type { FormEvent } from 'react';
import { COUNTRIES, LIMIT_OPTIONS, type RateLimitInfo, type SearchType } from './types';

export interface SearchFormPanelProps {
  query: string;
  country: string;
  negativeKeywords: string;
  limit: number;
  searchType: SearchType;
  loading: boolean;
  progressMessage: string;
  rateLimit: RateLimitInfo | null;
  onQueryChange: (value: string) => void;
  onCountryChange: (value: string) => void;
  onNegativeKeywordsChange: (value: string) => void;
  onLimitChange: (value: number) => void;
  onSearchTypeChange: (value: SearchType) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void | Promise<void>;
}

export function SearchFormPanel({
  query,
  country,
  negativeKeywords,
  limit,
  searchType,
  loading,
  progressMessage,
  rateLimit,
  onQueryChange,
  onCountryChange,
  onNegativeKeywordsChange,
  onLimitChange,
  onSearchTypeChange,
  onSubmit,
}: SearchFormPanelProps) {
  const estimatedCalls = LIMIT_OPTIONS.find((opt) => opt.value === limit)?.apiCalls ?? 1;

  return (
    <div className="bg-panel rounded-lg border border-line p-6">
      <h3 className="text-lg font-semibold mb-4">New Search</h3>
      <form onSubmit={(event) => void onSubmit(event)} className="space-y-4">
        <div className="flex flex-col sm:flex-row gap-4">
          <input
            type="text"
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
            placeholder="Search keyword (e.g. 'fitness', 'Nike')"
            className="flex-1 p-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
          />
          <select
            value={country}
            onChange={(e) => onCountryChange(e.target.value)}
            aria-label="Country"
            className="p-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none bg-panel"
          >
            {COUNTRIES.map((c) => (
              <option key={c.code} value={c.code}>
                {c.name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col sm:flex-row gap-4">
          <input
            type="text"
            value={negativeKeywords}
            onChange={(e) => onNegativeKeywordsChange(e.target.value)}
            placeholder="Negative keywords (comma-separated)"
            className="flex-1 p-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
          />
          <select
            value={limit}
            onChange={(e) => onLimitChange(Number.parseInt(e.target.value, 10))}
            aria-label="Ad limit"
            className="p-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none bg-panel"
          >
            {LIMIT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="research-search-type" className="block text-sm font-medium text-secondary mb-2">
            Search Type
          </label>
          <select
            id="research-search-type"
            value={searchType}
            onChange={(e) => onSearchTypeChange(e.target.value as SearchType)}
            className="w-full p-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none bg-panel"
          >
            <option value="one_time">One-Time Search</option>
            <option value="scheduled_daily">Scheduled Daily</option>
            <option value="scheduled_weekly">Scheduled Weekly</option>
          </select>
        </div>

        <div className="bg-info-soft border border-info-line rounded-lg p-3 text-sm space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-secondary">
              API Calls: <strong>{estimatedCalls}</strong>
            </span>
            <span className="text-muted">(Facebook Ads Library API limit: 300 ads/call)</span>
          </div>
          {rateLimit && (
            <div className="flex items-center justify-between pt-2 border-t border-info-line">
              <span className="text-secondary">
                Rate Limit:{' '}
                <strong className={rateLimit.remaining < 50 ? 'text-danger' : 'text-success'}>
                  {rateLimit.remaining}/{rateLimit.limit}
                </strong>{' '}
                remaining
              </span>
              {rateLimit.reset_in_seconds > 0 && (
                <span className="text-muted">
                  Resets in {Math.ceil(rateLimit.reset_in_seconds / 60)} min
                </span>
              )}
            </div>
          )}
        </div>

        {loading && progressMessage && (
          <div className="bg-warning-soft border border-warning-line rounded-lg p-3 text-sm">
            <div className="flex items-center gap-2">
              <svg
                className="animate-spin h-5 w-5 text-warning"
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <circle
                  className="opacity-25"
                  cx="12"
                  cy="12"
                  r="10"
                  stroke="currentColor"
                  strokeWidth="4"
                />
                <path
                  className="opacity-75"
                  fill="currentColor"
                  d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                />
              </svg>
              <span className="text-secondary">{progressMessage}</span>
            </div>
          </div>
        )}

        <button
          type="submit"
          disabled={loading}
          className="w-full px-6 py-3 bg-brand text-white font-semibold rounded-lg hover:bg-brand-hover transition-colors disabled:opacity-50"
        >
          {loading ? 'Scraping\u2026' : 'Scrape & Save'}
        </button>
      </form>
    </div>
  );
}
