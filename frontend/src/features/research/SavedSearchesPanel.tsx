import { useState } from 'react';
import { ConfirmationModal } from '@adstudio/ui';
import type { SavedSearchItem } from './types';

export interface SavedSearchesPanelProps {
  searches: readonly SavedSearchItem[];
  onViewSearch: (search: SavedSearchItem) => void;
  onDeleteSearch: (searchId: string) => void | Promise<void>;
}

function formatScheduleBadge(searchType: string): { label: string; className: string } {
  if (searchType === 'scheduled_daily') {
    return { label: 'Daily', className: 'bg-info-soft text-info' };
  }
  if (searchType === 'scheduled_weekly') {
    return { label: 'Weekly', className: 'bg-highlight-soft text-highlight' };
  }
  return { label: searchType, className: 'bg-inset text-secondary' };
}

export function SavedSearchesPanel({
  searches,
  onViewSearch,
  onDeleteSearch,
}: SavedSearchesPanelProps) {
  const [pendingDelete, setPendingDelete] = useState<SavedSearchItem | null>(null);

  const confirmDelete = async () => {
    if (!pendingDelete) {
      return;
    }
    const targetId = pendingDelete.id;
    setPendingDelete(null);
    await onDeleteSearch(targetId);
  };

  return (
    <div className="bg-panel rounded-lg border border-line p-6">
      <h3 className="text-lg font-semibold mb-4">Saved Searches</h3>
      {searches.length === 0 ? (
        <p className="text-muted text-center py-8">No searches yet for this vertical.</p>
      ) : (
        <div className="space-y-4">
          {searches.map((search) => {
            const badge = formatScheduleBadge(search.search_type);
            const hasMetrics = Boolean(
              search.ads_requested ||
                search.ads_returned ||
                search.ads_new ||
                search.ads_duplicate,
            );
            return (
              <div
                key={search.id}
                className="border border-line rounded-lg p-4 hover:shadow-md transition-shadow"
              >
                <div className="flex justify-between items-start">
                  <div className="flex-1">
                    <div className="flex items-center gap-2">
                      <h4 className="text-lg font-semibold text-foreground">
                        &quot;{search.query}&quot; in {search.country}
                      </h4>
                      {search.search_type !== 'one_time' && (
                        <span className={`px-2 py-1 text-xs rounded ${badge.className}`}>
                          {badge.label}
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-muted mt-1">
                      {search.ads?.length || 0} ads •{' '}
                      {new Date(search.created_at).toLocaleString()}
                    </p>
                    {hasMetrics && (
                      <p className="text-xs text-faint mt-1">
                        Requested: {search.ads_requested || 0} • Returned:{' '}
                        {search.ads_returned || 0} • New: {search.ads_new || 0} • Duplicates:{' '}
                        {search.ads_duplicate || 0}
                      </p>
                    )}
                    {search.negative_keywords && search.negative_keywords.length > 0 && (
                      <p className="text-xs text-faint mt-1">
                        Excluded: {search.negative_keywords.join(', ')}
                      </p>
                    )}
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => onViewSearch(search)}
                      className="px-4 py-2 text-sm bg-brand text-white rounded hover:bg-brand-hover"
                    >
                      View Ads
                    </button>
                    <button
                      type="button"
                      onClick={() => setPendingDelete(search)}
                      className="px-4 py-2 text-sm bg-red-600 text-white rounded hover:bg-red-700"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <ConfirmationModal
        open={pendingDelete !== null}
        title="Delete Saved Search"
        description={
          pendingDelete
            ? `Permanently delete saved search "${pendingDelete.query}" and remove its stored ad records?`
            : ''
        }
        confirmLabel="Delete Search"
        cancelLabel="Cancel"
        variant="danger"
        onConfirm={confirmDelete}
        onClose={() => setPendingDelete(null)}
      />
    </div>
  );
}
