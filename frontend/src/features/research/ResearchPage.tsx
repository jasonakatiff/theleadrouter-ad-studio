import { SavedSearchesPanel } from './SavedSearchesPanel';
import { AggregatedAdsPanel, ScrapedAdsList } from './ScrapedAdsList';
import { SearchFormPanel } from './SearchFormPanel';
import { useResearchController } from './useResearchController';
import { CreateVerticalModal, VerticalsDrawer } from './VerticalsDrawer';

export function ResearchPage() {
  const ctrl = useResearchController();

  const verticalSearches = ctrl.selectedVertical
    ? ctrl.savedSearches.filter((s) => s.vertical_id === ctrl.selectedVertical?.id)
    : [];

  return (
    <div className="container mx-auto px-4 py-8">
      <div className="mb-8">
        <h1 className="text-3xl font-bold text-foreground">Ad Research</h1>
        <p className="text-secondary mt-2">
          Scrape Facebook Ads Library and save searches with ads
        </p>
      </div>

      {ctrl.activeTab === 'verticals' && !ctrl.selectedVertical && (
        <VerticalsDrawer
          verticals={ctrl.verticals}
          onSelectVertical={(vertical) => {
            ctrl.setSelectedVertical(vertical);
            ctrl.setActiveTab('vertical-detail');
          }}
          onOpenCreateModal={() => ctrl.setShowVerticalModal(true)}
        />
      )}

      {ctrl.activeTab === 'vertical-detail' && ctrl.selectedVertical && (
        <div className="space-y-6">
          <div className="flex items-center gap-4 mb-6">
            <button
              type="button"
              onClick={() => {
                ctrl.setSelectedVertical(null);
                ctrl.setActiveTab('verticals');
              }}
              className="text-secondary hover:text-foreground"
            >
              ← Back to Verticals
            </button>
            <div>
              <h2 className="text-2xl font-bold">{ctrl.selectedVertical.name}</h2>
              {ctrl.selectedVertical.description && (
                <p className="text-secondary">{ctrl.selectedVertical.description}</p>
              )}
            </div>
          </div>

          <div className="border-b border-line">
            <div className="flex gap-4">
              <button
                type="button"
                onClick={() => ctrl.setVerticalTab('aggregated')}
                className={`px-4 py-2 font-medium border-b-2 transition-colors ${
                  ctrl.verticalTab === 'aggregated'
                    ? 'border-indigo-600 text-highlight'
                    : 'border-transparent text-secondary hover:text-foreground'
                }`}
              >
                Aggregated Ads
              </button>
              <button
                type="button"
                onClick={() => ctrl.setVerticalTab('search')}
                className={`px-4 py-2 font-medium border-b-2 transition-colors ${
                  ctrl.verticalTab === 'search'
                    ? 'border-indigo-600 text-highlight'
                    : 'border-transparent text-secondary hover:text-foreground'
                }`}
              >
                Search &amp; History
              </button>
            </div>
          </div>

          {ctrl.verticalTab === 'aggregated' && (
            <AggregatedAdsPanel
              aggregatedAds={ctrl.aggregatedAds}
              pageAds={ctrl.pageAds}
              expandedPages={ctrl.expandedPages}
              filterText={ctrl.aggregatedFilter}
              onFilterTextChange={ctrl.setAggregatedFilter}
              onTogglePage={ctrl.toggleAggregatedPage}
              onBlockPage={ctrl.handleBlockPage}
            />
          )}

          {ctrl.verticalTab === 'search' && (
            <div className="space-y-6">
              <SearchFormPanel
                query={ctrl.query}
                country={ctrl.country}
                negativeKeywords={ctrl.negativeKeywords}
                limit={ctrl.limit}
                searchType={ctrl.searchType}
                loading={ctrl.loading}
                progressMessage={ctrl.progressMessage}
                rateLimit={ctrl.rateLimit}
                onQueryChange={ctrl.setQuery}
                onCountryChange={ctrl.setCountry}
                onNegativeKeywordsChange={ctrl.setNegativeKeywords}
                onLimitChange={ctrl.setLimit}
                onSearchTypeChange={ctrl.setSearchType}
                onSubmit={ctrl.handleScrape}
              />
              <SavedSearchesPanel
                searches={verticalSearches}
                onViewSearch={ctrl.handleViewSearch}
                onDeleteSearch={ctrl.handleDeleteSearch}
              />
            </div>
          )}
        </div>
      )}

      {ctrl.activeTab === 'ads' && ctrl.selectedVertical && (
        <ScrapedAdsList
          verticalName={ctrl.selectedVertical.name}
          savedSearches={ctrl.savedSearches}
          verticalId={ctrl.selectedVertical.id}
          blacklist={ctrl.blacklist}
          expandedPages={ctrl.expandedPages}
          onBack={() => {
            ctrl.setSelectedSearch(null);
            ctrl.setActiveTab('vertical-detail');
          }}
          onTogglePage={ctrl.toggleNamedPage}
          onBlockPage={ctrl.handleBlockPage}
        />
      )}

      <CreateVerticalModal
        open={ctrl.showVerticalModal}
        name={ctrl.newVerticalName}
        description={ctrl.newVerticalDescription}
        onChangeName={ctrl.setNewVerticalName}
        onChangeDescription={ctrl.setNewVerticalDescription}
        onCancel={() => {
          ctrl.setShowVerticalModal(false);
          ctrl.setNewVerticalName('');
          ctrl.setNewVerticalDescription('');
        }}
        onCreate={ctrl.handleCreateVertical}
      />
    </div>
  );
}
