import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { useLocation } from 'react-router-dom';
import { ApiRequestError } from '@adstudio/ui';
import { useToast } from '../../context/ToastContext';
import {
  addToBlacklist,
  createVertical,
  deleteSavedSearch,
  filterAdsByBlacklists,
  getApiUsage,
  getBlacklist,
  getKeywordBlacklist,
  getRateLimit,
  getSavedSearches,
  getVerticalAggregatedAds,
  getVerticalPageAds,
  getVerticals,
  searchAndSave,
} from './researchApi';
import {
  LIMIT_OPTIONS,
  type AggregatedPageSummary,
  type BlacklistKeywordEntry,
  type BlacklistPageEntry,
  type RateLimitInfo,
  type ResearchTab,
  type SavedSearchItem,
  type ScrapedAdItem,
  type SearchType,
  type Vertical,
  type VerticalSubTab,
} from './types';

interface ToastActions {
  showSuccess: (message: string) => void;
  showError: (message: string) => void;
  showInfo: (message: string) => void;
}

export function useResearchController() {
  const { showSuccess, showError, showInfo } = useToast() as ToastActions;
  const location = useLocation();

  const [query, setQuery] = useState('');
  const [country, setCountry] = useState('US');
  const [negativeKeywords, setNegativeKeywords] = useState('');
  const [limit, setLimit] = useState(300);
  const [searchType, setSearchType] = useState<SearchType>('one_time');
  const [savedSearches, setSavedSearches] = useState<SavedSearchItem[]>([]);
  const [selectedSearch, setSelectedSearch] = useState<SavedSearchItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [progressMessage, setProgressMessage] = useState('');

  const [activeTab, setActiveTab] = useState<ResearchTab>('verticals');
  const [verticalTab, setVerticalTab] = useState<VerticalSubTab>('aggregated');
  const [selectedVertical, setSelectedVertical] = useState<Vertical | null>(null);

  const [blacklist, setBlacklist] = useState<BlacklistPageEntry[]>([]);
  const [keywordBlacklist, setKeywordBlacklist] = useState<BlacklistKeywordEntry[]>([]);
  const [rateLimit, setRateLimit] = useState<RateLimitInfo | null>(null);

  const [verticals, setVerticals] = useState<Vertical[]>([]);
  const [showVerticalModal, setShowVerticalModal] = useState(false);
  const [newVerticalName, setNewVerticalName] = useState('');
  const [newVerticalDescription, setNewVerticalDescription] = useState('');

  const [expandedPages, setExpandedPages] = useState<Set<string>>(new Set());
  const [aggregatedAds, setAggregatedAds] = useState<AggregatedPageSummary[]>([]);
  const [pageAds, setPageAds] = useState<Record<string, ScrapedAdItem[]>>({});
  const [aggregatedFilter, setAggregatedFilter] = useState('');

  const loadRateLimit = useCallback(async () => {
    try {
      setRateLimit(await getRateLimit());
    } catch {
      setRateLimit(null);
    }
  }, []);

  const loadVerticals = useCallback(async () => {
    try {
      const data = await getVerticals();
      setVerticals(Array.isArray(data) ? data : []);
    } catch {
      setVerticals([]);
    }
  }, []);

  const loadBlacklist = useCallback(async () => {
    try {
      const data = await getBlacklist();
      setBlacklist(Array.isArray(data) ? data : []);
    } catch {
      setBlacklist([]);
    }
  }, []);

  const loadKeywordBlacklist = useCallback(async () => {
    try {
      const data = await getKeywordBlacklist();
      setKeywordBlacklist(Array.isArray(data) ? data : []);
    } catch {
      setKeywordBlacklist([]);
    }
  }, []);

  const loadSavedSearches = useCallback(async () => {
    try {
      const data = await getSavedSearches();
      setSavedSearches(Array.isArray(data) ? data : []);
    } catch {
      setSavedSearches([]);
    }
  }, []);

  const loadAggregatedAds = useCallback(
    async (verticalId: string) => {
      try {
        const data = await getVerticalAggregatedAds(verticalId);
        setAggregatedAds(Array.isArray(data) ? data : []);
      } catch {
        showError('Failed to load aggregated ads');
        setAggregatedAds([]);
      }
    },
    [showError],
  );

  useEffect(() => {
    if (!selectedVertical) {
      setActiveTab('verticals');
    }
  }, [location.pathname, selectedVertical]);

  useEffect(() => {
    void loadVerticals();
    void loadRateLimit();

    if (activeTab === 'saved-searches') {
      void loadSavedSearches();
      void getApiUsage().catch(() => []);
      void loadBlacklist();
      void loadKeywordBlacklist();
    }

    if (activeTab === 'vertical-detail' && selectedVertical) {
      void loadBlacklist();
      void loadKeywordBlacklist();
      void loadSavedSearches();
      void loadAggregatedAds(selectedVertical.id);
    }
  }, [
    activeTab,
    selectedVertical,
    loadVerticals,
    loadRateLimit,
    loadSavedSearches,
    loadBlacklist,
    loadKeywordBlacklist,
    loadAggregatedAds,
  ]);

  const toggleAggregatedPage = async (pageId: string) => {
    const next = new Set(expandedPages);
    if (next.has(pageId)) {
      next.delete(pageId);
      setExpandedPages(next);
      return;
    }

    next.add(pageId);
    setExpandedPages(next);

    if (!pageAds[pageId] && selectedVertical) {
      try {
        const ads = await getVerticalPageAds(selectedVertical.id, pageId);
        setPageAds((prev) => ({ ...prev, [pageId]: Array.isArray(ads) ? ads : [] }));
      } catch {
        showError('Failed to load ads for this page');
        setPageAds((prev) => ({ ...prev, [pageId]: [] }));
      }
    }
  };

  const toggleNamedPage = (pageName: string) => {
    const next = new Set(expandedPages);
    if (next.has(pageName)) {
      next.delete(pageName);
    } else {
      next.add(pageName);
    }
    setExpandedPages(next);
  };

  const handleCreateVertical = async () => {
    if (!newVerticalName.trim()) {
      showError('Enter vertical name');
      return;
    }

    try {
      await createVertical(newVerticalName.trim(), newVerticalDescription.trim() || null);
      showSuccess(`Created vertical "${newVerticalName.trim()}"`);
      setNewVerticalName('');
      setNewVerticalDescription('');
      setShowVerticalModal(false);
      await loadVerticals();
    } catch {
      showError('Failed to create vertical');
    }
  };

  const handleScrape = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!query.trim()) {
      showError('Enter search term');
      return;
    }

    setLoading(true);
    const apiCalls = LIMIT_OPTIONS.find((opt) => opt.value === limit)?.apiCalls ?? 1;
    setProgressMessage(
      `Fetching ads from Facebook (${apiCalls} API call${apiCalls > 1 ? 's' : ''})\u2026`,
    );
    showInfo('Starting scrape\u2026');

    try {
      const negativeList = negativeKeywords
        .split(',')
        .map((kw) => kw.trim())
        .filter((kw) => kw.length > 0);

      setProgressMessage('Processing and filtering ads\u2026');
      const result = await searchAndSave({
        query: query.trim(),
        platform: 'facebook',
        limit,
        country,
        offset: 0,
        exclude_ids: [],
        negative_keywords: negativeList,
        vertical_id: selectedVertical?.id ?? null,
        search_type: searchType,
        schedule_config: null,
      });

      setProgressMessage('Saving to database\u2026');
      showSuccess(`Saved ${result.ads_count} ads from search`);
      setQuery('');
      setNegativeKeywords('');
      await Promise.all([loadSavedSearches(), loadRateLimit()]);
      void getApiUsage().catch(() => []);

      if (selectedVertical) {
        await loadAggregatedAds(selectedVertical.id);
        setActiveTab('vertical-detail');
      }
    } catch (err) {
      const message =
        err instanceof ApiRequestError ? err.message : 'Scrape failed. Try again.';
      showError(message);
    } finally {
      setLoading(false);
      setProgressMessage('');
    }
  };

  const handleDeleteSearch = async (searchId: string) => {
    try {
      await deleteSavedSearch(searchId);
      showSuccess('Search deleted');
      await loadSavedSearches();
      if (selectedSearch?.id === searchId) {
        setSelectedSearch(null);
      }
    } catch {
      showError('Failed to delete');
    }
  };

  const handleViewSearch = (search: SavedSearchItem) => {
    setSelectedSearch({
      ...search,
      ads: filterAdsByBlacklists(search.ads ?? [], blacklist, keywordBlacklist),
    });
    setActiveTab('ads');
  };

  const handleBlockPage = async (pageName: string) => {
    if (!pageName.trim()) {
      return;
    }
    try {
      await addToBlacklist(pageName);
      showSuccess(`Added "${pageName}" to blacklist`);
      await loadBlacklist();
      if (selectedVertical) {
        await loadAggregatedAds(selectedVertical.id);
      }
      if (selectedSearch) {
        setSelectedSearch({
          ...selectedSearch,
          ads: selectedSearch.ads.filter(
            (ad) => (ad.brand_name ?? '').toLowerCase() !== pageName.toLowerCase(),
          ),
        });
      }
    } catch (err) {
      const message =
        err instanceof ApiRequestError ? err.message : 'Failed to add to blacklist';
      showError(message);
    }
  };

  return {
    query,
    setQuery,
    country,
    setCountry,
    negativeKeywords,
    setNegativeKeywords,
    limit,
    setLimit,
    searchType,
    setSearchType,
    savedSearches,
    setSelectedSearch,
    loading,
    progressMessage,
    activeTab,
    setActiveTab,
    verticalTab,
    setVerticalTab,
    selectedVertical,
    setSelectedVertical,
    blacklist,
    rateLimit,
    verticals,
    showVerticalModal,
    setShowVerticalModal,
    newVerticalName,
    setNewVerticalName,
    newVerticalDescription,
    setNewVerticalDescription,
    expandedPages,
    aggregatedAds,
    pageAds,
    aggregatedFilter,
    setAggregatedFilter,
    toggleAggregatedPage,
    toggleNamedPage,
    handleCreateVertical,
    handleScrape,
    handleDeleteSearch,
    handleViewSearch,
    handleBlockPage,
  };
}
