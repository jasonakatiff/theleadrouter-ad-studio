import { safeExternalUrl } from '../../utils/safeUrl';
import type {
  AggregatedPageSummary,
  BlacklistPageEntry,
  SavedSearchItem,
  ScrapedAdItem,
} from './types';

export interface AggregatedAdsPanelProps {
  aggregatedAds: readonly AggregatedPageSummary[];
  pageAds: Readonly<Record<string, ScrapedAdItem[]>>;
  expandedPages: ReadonlySet<string>;
  filterText: string;
  onFilterTextChange: (value: string) => void;
  onTogglePage: (pageId: string) => void | Promise<void>;
  onBlockPage: (pageName: string) => void | Promise<void>;
}

export function AggregatedAdsPanel({
  aggregatedAds,
  pageAds,
  expandedPages,
  filterText,
  onFilterTextChange,
  onTogglePage,
  onBlockPage,
}: AggregatedAdsPanelProps) {
  const totalUniqueAds = aggregatedAds.reduce((sum, page) => sum + page.total_ads, 0);
  const normalizedFilter = filterText.trim().toLowerCase();
  const filteredPages = normalizedFilter
    ? aggregatedAds.filter((page) => page.page_name.toLowerCase().includes(normalizedFilter))
    : aggregatedAds;

  return (
    <div className="bg-panel rounded-lg border border-line p-6">
      <div className="flex justify-between items-center mb-4">
        <div>
          <h3 className="text-lg font-semibold">Unique Ads by Page</h3>
          {aggregatedAds.length > 0 && (
            <p className="text-sm text-secondary mt-1">
              Total: {totalUniqueAds} unique ads across {aggregatedAds.length} pages
            </p>
          )}
        </div>
        {aggregatedAds.length > 0 && (
          <input
            type="text"
            value={filterText}
            onChange={(e) => onFilterTextChange(e.target.value)}
            placeholder="Filter by keyword\u2026"
            className="px-4 py-2 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none w-64"
          />
        )}
      </div>

      {aggregatedAds.length === 0 ? (
        <p className="text-muted text-center py-8">
          No ads yet. Run a search to see aggregated results.
        </p>
      ) : filteredPages.length === 0 ? (
        <p className="text-muted text-center py-8">No pages match your filter.</p>
      ) : (
        <div className="space-y-2">
          {filteredPages.map((page) => {
            const isExpanded = expandedPages.has(page.page_id);
            const loadedAds = pageAds[page.page_id];
            const visibleAds =
              loadedAds && normalizedFilter
                ? loadedAds.filter(
                    (ad) =>
                      (ad.headline ?? '').toLowerCase().includes(normalizedFilter) ||
                      (ad.ad_copy ?? '').toLowerCase().includes(normalizedFilter) ||
                      (ad.cta_text ?? '').toLowerCase().includes(normalizedFilter) ||
                      (ad.brand_name ?? '').toLowerCase().includes(normalizedFilter),
                  )
                : loadedAds;

            return (
              <div key={page.page_id} className="border border-line rounded-lg overflow-hidden">
                <div className="px-4 py-3 bg-subtle flex items-center justify-between">
                  <div className="flex-1 flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => void onTogglePage(page.page_id)}
                      aria-label={`Toggle ads for ${page.page_name}`}
                      className="text-secondary hover:text-foreground transition-transform cursor-pointer select-none"
                      style={{ transform: isExpanded ? 'rotate(90deg)' : 'rotate(0deg)' }}
                    >
                      ▶
                    </button>
                    <div>
                      <h4 className="font-semibold text-foreground">{page.page_name}</h4>
                      <div className="flex items-center gap-4 mt-1 text-sm">
                        <span className="text-secondary font-medium">
                          {page.total_ads} unique ads
                        </span>
                        <div className="flex items-center gap-3 text-xs">
                          {page.image_count > 0 && (
                            <span className="inline-flex items-center px-2 py-1 bg-info-soft text-info rounded">
                              📷 {page.image_count} images
                            </span>
                          )}
                          {page.video_count > 0 && (
                            <span className="inline-flex items-center px-2 py-1 bg-highlight-soft text-highlight rounded">
                              🎥 {page.video_count} videos
                            </span>
                          )}
                          {page.carousel_count > 0 && (
                            <span className="inline-flex items-center px-2 py-1 bg-success-soft text-success rounded">
                              🎠 {page.carousel_count} carousels
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void onBlockPage(page.page_name)}
                    className="px-3 py-1 text-sm bg-danger-soft text-danger rounded hover:bg-danger-soft"
                  >
                    Block Page
                  </button>
                </div>

                {isExpanded && (
                  <div className="px-4 py-3 bg-panel border-t border-line">
                    {!visibleAds ? (
                      <div className="text-center py-4 text-muted">Loading ads…</div>
                    ) : visibleAds.length === 0 ? (
                      <div className="text-center py-4 text-muted">
                        {normalizedFilter ? 'No ads match your filter.' : 'No ads found'}
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {visibleAds.map((ad) => {
                          const seenCount = ad.seen_count ?? 1;
                          return (
                            <div
                              key={ad.id}
                              className="border border-line rounded p-3 hover:shadow-sm"
                            >
                              <div className="flex justify-between items-start mb-2">
                                <div className="flex-1">
                                  {ad.headline && (
                                    <h5 className="font-semibold text-foreground">{ad.headline}</h5>
                                  )}
                                  {ad.ad_copy && (
                                    <p className="text-sm text-secondary mt-1">{ad.ad_copy}</p>
                                  )}
                                </div>
                                {ad.media_type && (
                                  <span className="ml-2 px-2 py-1 text-xs bg-inset text-secondary rounded">
                                    {ad.media_type}
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center justify-between text-xs text-muted mt-2">
                                <div className="flex items-center gap-3">
                                  {ad.cta_text && (
                                    <span className="px-2 py-1 bg-info-soft text-info rounded">
                                      CTA: {ad.cta_text}
                                    </span>
                                  )}
                                  <span
                                    className={`px-2 py-1 rounded font-medium ${
                                      seenCount > 1
                                        ? 'bg-success-soft text-success'
                                        : 'bg-inset text-secondary'
                                    }`}
                                  >
                                    Seen {seenCount}x
                                  </span>
                                </div>
                                {safeExternalUrl(ad.ad_link) && (
                                  <a
                                    href={safeExternalUrl(ad.ad_link) ?? undefined}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="text-highlight hover:text-highlight"
                                  >
                                    View Ad →
                                  </a>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

interface GroupedAdEntry extends ScrapedAdItem {
  searches: Set<string>;
}

export interface VerticalAllAdsTableProps {
  verticalName: string;
  savedSearches: readonly SavedSearchItem[];
  verticalId: string;
  blacklist: readonly BlacklistPageEntry[];
  expandedPages: ReadonlySet<string>;
  onBack: () => void;
  onTogglePage: (pageName: string) => void;
  onBlockPage: (pageName: string) => void | Promise<void>;
}

export function ScrapedAdsList({
  verticalName,
  savedSearches,
  verticalId,
  blacklist,
  expandedPages,
  onBack,
  onTogglePage,
  onBlockPage,
}: VerticalAllAdsTableProps) {
  const blacklistedPageNames = new Set(blacklist.map((b) => b.page_name.toLowerCase()));
  const adsByPage = new Map<string, Map<string, GroupedAdEntry>>();

  for (const search of savedSearches) {
    if (search.vertical_id !== verticalId) {
      continue;
    }
    for (const ad of search.ads ?? []) {
      const brandLower = (ad.brand_name ?? '').toLowerCase();
      if (brandLower && blacklistedPageNames.has(brandLower)) {
        continue;
      }
      const pageName = ad.brand_name || 'Unknown Page';
      let uniqueMap = adsByPage.get(pageName);
      if (!uniqueMap) {
        uniqueMap = new Map<string, GroupedAdEntry>();
        adsByPage.set(pageName, uniqueMap);
      }
      const existing = uniqueMap.get(ad.id);
      if (existing) {
        existing.searches.add(search.query);
      } else {
        uniqueMap.set(ad.id, { ...ad, searches: new Set([search.query]) });
      }
    }
  }

  const pageGroups = Array.from(adsByPage.entries())
    .map(([pageName, uniqueMap]) => ({
      pageName,
      ads: Array.from(uniqueMap.values()),
      totalAds: uniqueMap.size,
    }))
    .sort((a, b) => b.totalAds - a.totalAds);

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <div>
          <button
            type="button"
            onClick={onBack}
            className="text-highlight hover:text-highlight mb-2 flex items-center gap-1"
          >
            ← Back to Searches
          </button>
          <h2 className="text-2xl font-bold text-foreground">{verticalName} - All Ads</h2>
          <p className="text-secondary mt-1">Grouped by page</p>
        </div>
      </div>

      {pageGroups.length === 0 ? (
        <div className="text-center py-16 bg-panel rounded-lg border border-line">
          <p className="text-muted">No ads found in this vertical</p>
        </div>
      ) : (
        <div className="space-y-2">
          {pageGroups.map(({ pageName, ads, totalAds }) => (
            <div key={pageName} className="bg-panel rounded-lg border border-line overflow-hidden">
              <div className="w-full px-4 py-3 flex items-center justify-between hover:bg-subtle transition-colors">
                <button
                  type="button"
                  onClick={() => onTogglePage(pageName)}
                  className="flex items-center gap-3 text-left flex-1"
                >
                  <span className="text-faint">{expandedPages.has(pageName) ? '▼' : '▶'}</span>
                  <div>
                    <h3 className="font-semibold text-foreground">{pageName}</h3>
                    <p className="text-sm text-muted">{totalAds} unique ads</p>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => void onBlockPage(pageName)}
                  className="px-3 py-1 text-sm bg-danger-soft text-danger rounded hover:bg-danger-soft"
                >
                  Block Page
                </button>
              </div>

              {expandedPages.has(pageName) && (
                <div className="border-t border-line overflow-x-auto">
                  <table className="min-w-full">
                    <thead className="bg-subtle">
                      <tr>
                        <th className="px-4 py-2 text-left text-xs font-medium text-muted uppercase">
                          Headline
                        </th>
                        <th className="px-4 py-2 text-left text-xs font-medium text-muted uppercase">
                          Ad Copy
                        </th>
                        <th className="px-4 py-2 text-left text-xs font-medium text-muted uppercase">
                          CTA
                        </th>
                        <th className="px-4 py-2 text-left text-xs font-medium text-muted uppercase">
                          Searches
                        </th>
                        <th className="px-4 py-2 text-left text-xs font-medium text-muted uppercase">
                          Seen
                        </th>
                        <th className="px-4 py-2 text-left text-xs font-medium text-muted uppercase">
                          Started
                        </th>
                        <th className="px-4 py-2 text-left text-xs font-medium text-muted uppercase">
                          Actions
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {ads.map((ad) => (
                        <tr key={ad.id} className="hover:bg-subtle">
                          <td className="px-4 py-2 text-sm text-secondary max-w-xs">
                            <div className="line-clamp-2">{ad.headline || '-'}</div>
                          </td>
                          <td className="px-4 py-2 text-sm text-secondary max-w-md">
                            <div className="line-clamp-2">{ad.ad_copy || '-'}</div>
                          </td>
                          <td className="px-4 py-2 text-sm">
                            {ad.cta_text && (
                              <span className="inline-block px-2 py-1 bg-highlight-soft text-highlight rounded text-xs">
                                {ad.cta_text}
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-2 text-sm">
                            <div className="flex gap-1 flex-wrap">
                              {Array.from(ad.searches).map((searchQuery) => (
                                <span
                                  key={searchQuery}
                                  className="px-2 py-1 bg-info-soft text-info rounded text-xs"
                                >
                                  {searchQuery}
                                </span>
                              ))}
                            </div>
                          </td>
                          <td className="px-4 py-2 text-sm text-secondary text-center">
                            <span className="inline-flex items-center px-2 py-1 bg-success-soft text-success rounded text-xs font-semibold">
                              {ad.seen_count ?? 1}x
                            </span>
                          </td>
                          <td className="px-4 py-2 text-sm text-muted whitespace-nowrap">
                            {ad.start_date ? new Date(ad.start_date).toLocaleDateString() : '-'}
                          </td>
                          <td className="px-4 py-2 text-sm whitespace-nowrap">
                            {safeExternalUrl(ad.ad_link) && (
                              <a
                                href={safeExternalUrl(ad.ad_link) ?? undefined}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="text-highlight hover:text-highlight"
                              >
                                View
                              </a>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
