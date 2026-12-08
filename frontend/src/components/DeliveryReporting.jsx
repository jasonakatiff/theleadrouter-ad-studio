import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
    ArrowDown,
    ArrowUp,
    ArrowUpDown,
    BarChart,
    Bookmark,
    Check,
    ChevronDown,
    Columns3,
    Pencil,
    RefreshCw,
    Search,
    SlidersHorizontal,
    Star,
    Trash2,
} from 'lucide-react';
import { useToast } from '../context/ToastContext';
import { sourceLabel } from '../lib/creatives';
import { deliveryRequest, DELIVERY_PAGE_SIZE } from '../lib/delivery';
import {
    COLUMN_BY_ID,
    CONVERSION_EVENTS,
    DATE_RANGE_OPTIONS,
    DEFAULT_REPORT_VIEWS,
    STATUS_FILTER_OPTIONS,
    aggregateRowsByAd,
    enrichReportRow,
    filterAndSortReportRows,
    statusBadgeInfo,
    summarizeReportRows,
} from '../lib/reportViews';
import ConfirmationModal from './ConfirmationModal';
import { ReportColumnsModal } from './ReportColumnsModal';

const AGGREGATE_FETCH_LIMIT = 500;

function rankingTone(value) {
    const upper = String(value || '').toUpperCase();
    if (upper.startsWith('ABOVE')) return 'bg-emerald-500/15 text-emerald-700 border-emerald-500/30';
    if (upper.startsWith('BELOW')) return 'bg-red-500/15 text-red-700 border-red-500/30';
    return 'bg-subtle text-secondary border-line';
}

export function DeliveryReporting() {
    const { showSuccess, showError } = useToast();
    const defaultPreset = DEFAULT_REPORT_VIEWS[0];

    const [savedViews, setSavedViews] = useState([]);
    const [activeViewId, setActiveViewId] = useState(defaultPreset.id);
    const [columns, setColumns] = useState(defaultPreset.columns);
    const [days, setDays] = useState(7);
    const [groupBy, setGroupBy] = useState('ad');
    const [sortBy, setSortBy] = useState(defaultPreset.sort_by);
    const [sortDir, setSortDir] = useState(defaultPreset.sort_dir);
    const [statusFilter, setStatusFilter] = useState('all');
    const [conversionEvent, setConversionEvent] = useState('offsite_conversion.fb_pixel_lead');
    const [search, setSearch] = useState('');
    const [offset, setOffset] = useState(0);

    const [report, setReport] = useState(null);
    const [error, setError] = useState('');
    const [refresh, setRefresh] = useState(0);

    const [menuOpen, setMenuOpen] = useState(false);
    const [customizerOpen, setCustomizerOpen] = useState(false);
    const [customizerSaveMode, setCustomizerSaveMode] = useState(false);
    const [editingView, setEditingView] = useState(null);
    const [deletingView, setDeletingView] = useState(null);
    const menuRef = useRef(null);

    const applyView = useCallback((view) => {
        setActiveViewId(view.id);
        setColumns(view.columns);
        if (view.days) setDays(view.days);
        if (view.group_by) setGroupBy(view.group_by);
        if (view.sort_by) setSortBy(view.sort_by);
        if (view.sort_dir) setSortDir(view.sort_dir);
        if (view.status_filter) setStatusFilter(view.status_filter);
        if (view.conversion_event) setConversionEvent(view.conversion_event);
        setOffset(0);
        setMenuOpen(false);
    }, []);

    // Load saved views once on mount and auto-apply user's default view if set.
    useEffect(() => {
        let active = true;
        deliveryRequest('/report-views')
            .then((data) => {
                if (!active || !data) return;
                const list = Array.isArray(data.views) ? data.views : [];
                setSavedViews(list);
                const preferred = list.find((item) => item.is_default);
                if (preferred) applyView(preferred);
            })
            .catch(() => {
                // Saved views are additive; fall back silently to built-in presets if unavailable.
            });
        return () => {
            active = false;
        };
    }, [applyView]);

    // Close Columns menu on outside click or Escape.
    useEffect(() => {
        if (!menuOpen) return;
        const onPointerDown = (event) => {
            if (menuRef.current && !menuRef.current.contains(event.target)) {
                setMenuOpen(false);
            }
        };
        const onKeyDown = (event) => {
            if (event.key === 'Escape') setMenuOpen(false);
        };
        document.addEventListener('mousedown', onPointerDown);
        document.addEventListener('keydown', onKeyDown);
        return () => {
            document.removeEventListener('mousedown', onPointerDown);
            document.removeEventListener('keydown', onKeyDown);
        };
    }, [menuOpen]);

    // Fetch imported daily insights from backend (zero Meta API calls).
    useEffect(() => {
        const controller = new AbortController();
        const limit = groupBy === 'ad' ? AGGREGATE_FETCH_LIMIT : DELIVERY_PAGE_SIZE;
        const pageOffset = groupBy === 'ad' ? 0 : offset;
        const load = async () => {
            try {
                const data = await deliveryRequest(
                    `/report?days=${days}&limit=${limit}&offset=${pageOffset}`,
                    { signal: controller.signal },
                );
                if (!controller.signal.aborted) {
                    setReport(data);
                    setError('');
                }
            } catch (failure) {
                if (!controller.signal.aborted) setError(failure.message);
            }
        };
        load();
        return () => controller.abort();
    }, [days, groupBy, offset, refresh]);

    const activeView = useMemo(
        () =>
            savedViews.find((v) => v.id === activeViewId) ||
            DEFAULT_REPORT_VIEWS.find((v) => v.id === activeViewId) ||
            null,
        [savedViews, activeViewId],
    );

    const activeColumns = useMemo(
        () => columns.map((id) => COLUMN_BY_ID[id]).filter(Boolean),
        [columns],
    );

    const displayRows = useMemo(() => {
        if (!report?.data) return [];
        const base =
            groupBy === 'ad'
                ? aggregateRowsByAd(report.data, conversionEvent)
                : report.data.map((row) => enrichReportRow(row, conversionEvent));
        return filterAndSortReportRows(base, {
            search,
            statusFilter,
            sortBy,
            sortDir,
        });
    }, [report, groupBy, conversionEvent, search, statusFilter, sortBy, sortDir]);

    const summary = useMemo(() => summarizeReportRows(displayRows), [displayRows]);

    const isDirty = useMemo(() => {
        if (!activeView) return true;
        if (JSON.stringify(activeView.columns) !== JSON.stringify(columns)) return true;
        if (!activeView.isBuiltIn) {
            return (
                activeView.days !== days ||
                activeView.group_by !== groupBy ||
                activeView.sort_by !== sortBy ||
                activeView.sort_dir !== sortDir ||
                activeView.status_filter !== statusFilter ||
                activeView.conversion_event !== conversionEvent
            );
        }
        return false;
    }, [activeView, columns, days, groupBy, sortBy, sortDir, statusFilter, conversionEvent]);

    const handleSort = (columnId) => {
        if (sortBy === columnId) {
            setSortDir((prev) => (prev === 'desc' ? 'asc' : 'desc'));
        } else {
            setSortBy(columnId);
            setSortDir('desc');
        }
    };

    const handleSaveView = async ({ id, name, columns: chosenColumns, is_default }) => {
        const body = {
            name,
            columns: chosenColumns,
            days,
            group_by: groupBy,
            sort_by: sortBy,
            sort_dir: sortDir,
            status_filter: statusFilter,
            conversion_event: conversionEvent,
            is_default,
        };
        const saved = id
            ? await deliveryRequest(`/report-views/${encodeURIComponent(id)}`, {
                  method: 'PUT',
                  body,
              })
            : await deliveryRequest('/report-views', { method: 'POST', body });
        setSavedViews((prev) => {
            const cleared = saved.is_default
                ? prev.map((item) => ({ ...item, is_default: false }))
                : prev;
            return id
                ? cleared.map((item) => (item.id === saved.id ? saved : item))
                : [...cleared, saved];
        });
        setActiveViewId(saved.id);
        setColumns(saved.columns);
        showSuccess(id ? `Updated view "${saved.name}"` : `Saved view "${saved.name}"`);
    };

    const confirmDeleteView = async () => {
        if (!deletingView) return;
        const target = deletingView;
        setDeletingView(null);
        try {
            await deliveryRequest(`/report-views/${encodeURIComponent(target.id)}`, {
                method: 'DELETE',
            });
            setSavedViews((prev) => prev.filter((item) => item.id !== target.id));
            if (activeViewId === target.id) {
                applyView(DEFAULT_REPORT_VIEWS[0]);
            }
            showSuccess(`Deleted view "${target.name}"`);
        } catch (failure) {
            showError(failure.message || 'Could not delete view');
        }
    };

    const renderCell = (col, row) => {
        if (col.id === 'delivery') {
            const badge = statusBadgeInfo(row.effective_status);
            return (
                <span className="inline-flex items-center gap-2 whitespace-nowrap">
                    <span className={`w-2 h-2 rounded-full shrink-0 ${badge.dotClass}`} />
                    <span>{badge.label}</span>
                </span>
            );
        }
        if (
            ['quality_ranking', 'engagement_rate_ranking', 'conversion_rate_ranking'].includes(
                col.id,
            )
        ) {
            const formatted = col.format(row);
            if (formatted === '—') return <span className="text-muted">—</span>;
            return (
                <span
                    className={`inline-block text-xs px-2 py-0.5 rounded-full border whitespace-nowrap ${rankingTone(
                        row[col.id],
                    )}`}
                >
                    {formatted}
                </span>
            );
        }
        return col.format(row);
    };

    const activeViewLabel = activeView
        ? isDirty && activeView.isBuiltIn
            ? `${activeView.name} (Custom)`
            : activeView.name
        : 'Custom';

    return (
        <div className="max-w-7xl mx-auto space-y-5">
            <header className="flex flex-wrap justify-between items-start gap-4">
                <div>
                    <h2 className="text-3xl font-bold text-primary flex items-center gap-3">
                        <BarChart className="text-brand-ink" />
                        Meta ad performance
                    </h2>
                    <p className="mt-1.5 text-secondary text-sm">
                        Facebook Ads Manager-style reporting with preset and saved column views.
                    </p>
                </div>
                <Link to="/posting-queue" className="text-brand-ink underline text-sm">
                    Posting queue and sync status
                </Link>
            </header>

            <div className="bg-surface border border-line rounded-xl overflow-hidden shadow-sm">
                {/* Facebook Ads Manager-style toolbar */}
                <div className="p-4 border-b border-line bg-subtle space-y-3">
                    <div className="flex flex-wrap items-center gap-2.5">
                        <div className="relative flex-1 min-w-52 max-w-sm">
                            <Search
                                size={15}
                                className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
                            />
                            <input
                                type="search"
                                aria-label="Search ads"
                                placeholder="Search ads, IDs, creators, styles…"
                                value={search}
                                onChange={(event) => setSearch(event.target.value)}
                                className="w-full pl-9 pr-3 py-2 text-sm border border-line-strong rounded-lg bg-surface focus:ring-2 focus:ring-amber-500"
                            />
                        </div>

                        <select
                            aria-label="Delivery status filter"
                            value={statusFilter}
                            onChange={(event) => setStatusFilter(event.target.value)}
                            className="border border-line-strong rounded-lg px-3 py-2 text-sm bg-surface"
                        >
                            {STATUS_FILTER_OPTIONS.map((opt) => (
                                <option key={opt.id} value={opt.id}>
                                    {opt.label}
                                </option>
                            ))}
                        </select>

                        <select
                            aria-label="Reporting period"
                            value={days}
                            onChange={(event) => {
                                setReport(null);
                                setError('');
                                setDays(Number(event.target.value));
                                setOffset(0);
                            }}
                            className="border border-line-strong rounded-lg px-3 py-2 text-sm bg-surface"
                        >
                            {DATE_RANGE_OPTIONS.map((opt) => (
                                <option key={opt.days} value={opt.days}>
                                    {opt.label}
                                </option>
                            ))}
                        </select>

                        <select
                            aria-label="Results conversion event"
                            value={conversionEvent}
                            onChange={(event) => setConversionEvent(event.target.value)}
                            className="border border-line-strong rounded-lg px-3 py-2 text-sm bg-surface"
                        >
                            {CONVERSION_EVENTS.map((opt) => (
                                <option key={opt.id} value={opt.id}>
                                    Results: {opt.label}
                                </option>
                            ))}
                        </select>

                        <div
                            role="group"
                            aria-label="Row grouping"
                            className="inline-flex rounded-lg border border-line-strong bg-surface overflow-hidden text-sm"
                        >
                            <button
                                type="button"
                                aria-pressed={groupBy === 'ad'}
                                onClick={() => {
                                    setGroupBy('ad');
                                    setOffset(0);
                                }}
                                className={`px-3 py-2 ${
                                    groupBy === 'ad'
                                        ? 'bg-brand-soft text-brand-ink font-medium'
                                        : 'text-secondary hover:text-primary'
                                }`}
                            >
                                By Ad
                            </button>
                            <button
                                type="button"
                                aria-pressed={groupBy === 'daily'}
                                onClick={() => {
                                    setGroupBy('daily');
                                    setOffset(0);
                                }}
                                className={`px-3 py-2 border-l border-line-strong ${
                                    groupBy === 'daily'
                                        ? 'bg-brand-soft text-brand-ink font-medium'
                                        : 'text-secondary hover:text-primary'
                                }`}
                            >
                                Daily
                            </button>
                        </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2.5">
                        <div className="flex flex-wrap items-center gap-2">
                            {/* Columns / Views preset dropdown */}
                            <div ref={menuRef} className="relative">
                                <button
                                    type="button"
                                    aria-haspopup="menu"
                                    aria-expanded={menuOpen}
                                    onClick={() => setMenuOpen((open) => !open)}
                                    className="inline-flex items-center gap-2 px-3 py-2 text-sm font-medium border border-line-strong rounded-lg bg-surface hover:border-amber-500 text-primary"
                                >
                                    <Columns3 size={15} className="text-brand-ink" />
                                    <span>Columns: {activeViewLabel}</span>
                                    <ChevronDown size={14} className="text-muted" />
                                </button>

                                {menuOpen && (
                                    <div
                                        role="menu"
                                        aria-label="Column presets and saved views"
                                        className="absolute left-0 mt-2 w-80 max-h-[70vh] overflow-y-auto rounded-xl border border-line bg-surface shadow-xl z-30 p-2 space-y-2"
                                    >
                                        {savedViews.length > 0 && (
                                            <div className="space-y-1">
                                                <p className="px-2.5 pt-1 text-[11px] font-semibold uppercase tracking-wider text-muted">
                                                    Saved Views
                                                </p>
                                                {savedViews.map((view) => {
                                                    const selected = view.id === activeViewId;
                                                    return (
                                                        <div
                                                            key={view.id}
                                                            className={`flex items-center gap-1.5 rounded-lg px-2 py-1.5 ${
                                                                selected
                                                                    ? 'bg-brand-soft text-brand-ink'
                                                                    : 'hover:bg-subtle'
                                                            }`}
                                                        >
                                                            <button
                                                                type="button"
                                                                role="menuitem"
                                                                onClick={() => applyView(view)}
                                                                className="flex-1 text-left text-sm flex items-center gap-2 min-w-0"
                                                            >
                                                                {selected ? (
                                                                    <Check
                                                                        size={14}
                                                                        className="shrink-0"
                                                                    />
                                                                ) : (
                                                                    <Bookmark
                                                                        size={14}
                                                                        className="shrink-0 text-muted"
                                                                    />
                                                                )}
                                                                <span className="truncate font-medium">
                                                                    {view.name}
                                                                </span>
                                                                {view.is_default && (
                                                                    <Star
                                                                        size={12}
                                                                        className="shrink-0 fill-amber-500 text-amber-500"
                                                                        aria-label="Default view"
                                                                    />
                                                                )}
                                                            </button>
                                                            <button
                                                                type="button"
                                                                aria-label={`Edit view ${view.name}`}
                                                                onClick={() => {
                                                                    setMenuOpen(false);
                                                                    setEditingView(view);
                                                                    setCustomizerSaveMode(true);
                                                                    setCustomizerOpen(true);
                                                                }}
                                                                className="p-1 text-muted hover:text-primary"
                                                            >
                                                                <Pencil size={13} />
                                                            </button>
                                                            <button
                                                                type="button"
                                                                aria-label={`Delete view ${view.name}`}
                                                                onClick={() => {
                                                                    setMenuOpen(false);
                                                                    setDeletingView(view);
                                                                }}
                                                                className="p-1 text-muted hover:text-danger"
                                                            >
                                                                <Trash2 size={13} />
                                                            </button>
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        )}

                                        <div className="space-y-1">
                                            <p className="px-2.5 pt-1 text-[11px] font-semibold uppercase tracking-wider text-muted">
                                                Facebook Defaults
                                            </p>
                                            {DEFAULT_REPORT_VIEWS.map((preset) => {
                                                const selected =
                                                    preset.id === activeViewId && !isDirty;
                                                return (
                                                    <button
                                                        key={preset.id}
                                                        type="button"
                                                        role="menuitem"
                                                        onClick={() => applyView(preset)}
                                                        className={`w-full text-left rounded-lg px-2.5 py-2 ${
                                                            selected
                                                                ? 'bg-brand-soft text-brand-ink'
                                                                : 'hover:bg-subtle'
                                                        }`}
                                                    >
                                                        <div className="flex items-center justify-between gap-2 text-sm font-medium">
                                                            <span>{preset.name}</span>
                                                            {selected && <Check size={14} />}
                                                        </div>
                                                        <p className="text-xs text-muted mt-0.5 line-clamp-2">
                                                            {preset.description}
                                                        </p>
                                                    </button>
                                                );
                                            })}
                                        </div>

                                        <div className="border-t border-line pt-2">
                                            <button
                                                type="button"
                                                role="menuitem"
                                                onClick={() => {
                                                    setMenuOpen(false);
                                                    setEditingView(null);
                                                    setCustomizerSaveMode(false);
                                                    setCustomizerOpen(true);
                                                }}
                                                className="w-full flex items-center gap-2 px-2.5 py-2 text-sm font-medium text-brand-ink hover:bg-brand-soft rounded-lg"
                                            >
                                                <SlidersHorizontal size={14} />
                                                Customize columns…
                                            </button>
                                        </div>
                                    </div>
                                )}
                            </div>

                            <button
                                type="button"
                                onClick={() => {
                                    setEditingView(
                                        activeView && !activeView.isBuiltIn ? activeView : null,
                                    );
                                    setCustomizerSaveMode(true);
                                    setCustomizerOpen(true);
                                }}
                                className={`inline-flex items-center gap-1.5 px-3 py-2 text-sm rounded-lg border ${
                                    isDirty
                                        ? 'border-amber-600 bg-brand-soft text-brand-ink font-medium'
                                        : 'border-line-strong bg-surface text-secondary hover:text-primary'
                                }`}
                            >
                                <Bookmark size={14} />
                                {activeView && !activeView.isBuiltIn && isDirty
                                    ? 'Update view'
                                    : 'Save view'}
                            </button>
                        </div>

                        <button
                            type="button"
                            onClick={() => {
                                setReport(null);
                                setError('');
                                setRefresh((value) => value + 1);
                            }}
                            className="inline-flex items-center gap-1.5 bg-brand text-white rounded-lg px-3.5 py-2 text-sm font-medium"
                        >
                            <RefreshCw size={14} />
                            Refresh report
                        </button>
                    </div>
                </div>

                <p className="px-4 py-2.5 text-xs text-muted border-b border-line bg-surface">
                    7-day click / 1-day view attribution by conversion date. Dates follow each
                    account&apos;s timezone; spend stays in the account&apos;s currency.
                </p>

                {error && (
                    <p role="alert" className="p-4 text-danger text-sm">
                        {error}
                    </p>
                )}
                {!report && !error && (
                    <p role="status" className="p-6 text-sm text-muted">
                        Loading imported performance…
                    </p>
                )}
                {report && displayRows.length === 0 && (
                    <p className="p-6 text-sm text-secondary">
                        {report.data.length === 0
                            ? 'No performance data has been imported for this period. Check sync status in the posting queue.'
                            : 'No ads match the current search or status filter.'}
                    </p>
                )}

                {displayRows.length > 0 && (
                    <div className="overflow-x-auto">
                        <table className="w-full text-sm text-left border-collapse">
                            <thead className="bg-subtle text-xs text-secondary border-b border-line">
                                <tr>
                                    <th
                                        scope="col"
                                        className="sticky left-0 z-20 bg-subtle py-3 pl-4 pr-4 min-w-64 border-r border-line font-semibold"
                                    >
                                        <button
                                            type="button"
                                            onClick={() => handleSort('name')}
                                            className="inline-flex items-center gap-1.5 hover:text-primary"
                                        >
                                            <span>Ad name</span>
                                            {sortBy === 'name' ? (
                                                sortDir === 'asc' ? (
                                                    <ArrowUp size={13} className="text-brand-ink" />
                                                ) : (
                                                    <ArrowDown size={13} className="text-brand-ink" />
                                                )
                                            ) : (
                                                <ArrowUpDown size={12} className="text-muted" />
                                            )}
                                        </button>
                                    </th>
                                    {activeColumns.map((col) => (
                                        <th
                                            key={col.id}
                                            scope="col"
                                            className={`py-3 px-3.5 whitespace-nowrap font-semibold ${
                                                col.numeric ? 'text-right' : 'text-left'
                                            }`}
                                        >
                                            <button
                                                type="button"
                                                onClick={() => handleSort(col.id)}
                                                className={`inline-flex items-center gap-1 hover:text-primary ${
                                                    col.numeric ? 'flex-row-reverse' : ''
                                                }`}
                                            >
                                                <span>{col.label}</span>
                                                {sortBy === col.id ? (
                                                    sortDir === 'asc' ? (
                                                        <ArrowUp
                                                            size={13}
                                                            className="text-brand-ink"
                                                        />
                                                    ) : (
                                                        <ArrowDown
                                                            size={13}
                                                            className="text-brand-ink"
                                                        />
                                                    )
                                                ) : (
                                                    <ArrowUpDown size={12} className="text-muted" />
                                                )}
                                            </button>
                                        </th>
                                    ))}
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-line">
                                {displayRows.map((row) => (
                                    <tr key={row.id} className="hover:bg-brand-soft/30 align-top">
                                        <td className="sticky left-0 z-10 bg-surface py-3 pl-4 pr-4 border-r border-line min-w-64">
                                            <p className="font-medium text-primary leading-snug">
                                                {row.name}
                                            </p>
                                            <p className="text-xs text-muted mt-0.5">
                                                {row.account_id} · Ad {row.fb_ad_id}
                                            </p>
                                            <p className="text-xs text-muted">
                                                {sourceLabel(row.creative_snapshot?.source_type)} ·
                                                Creator: {row.creative_created_by_name || 'Unknown'}{' '}
                                                · Launched by: {row.launched_by_name || 'Unknown'}
                                            </p>
                                            {row.creative_snapshot && (
                                                <details className="text-xs mt-1">
                                                    <summary className="cursor-pointer text-secondary">
                                                        Creative metadata · rev{' '}
                                                        {row.creative_snapshot.metadata_revision}
                                                    </summary>
                                                    <dl className="mt-1 space-y-0.5 text-muted">
                                                        {Object.entries(
                                                            row.creative_snapshot.metadata || {},
                                                        ).map(([key, value]) => (
                                                            <div key={key}>
                                                                <dt className="inline">
                                                                    {key.replaceAll('_', ' ')}:{' '}
                                                                </dt>
                                                                <dd className="inline">
                                                                    {value || 'Unknown'}
                                                                </dd>
                                                            </div>
                                                        ))}
                                                    </dl>
                                                </details>
                                            )}
                                        </td>
                                        {activeColumns.map((col) => (
                                            <td
                                                key={col.id}
                                                className={`py-3 px-3.5 whitespace-nowrap ${
                                                    col.numeric ? 'text-right tabular-nums' : ''
                                                }`}
                                            >
                                                {renderCell(col, row)}
                                            </td>
                                        ))}
                                    </tr>
                                ))}
                            </tbody>
                            {summary && (
                                <tfoot className="bg-subtle border-t-2 border-line font-semibold text-primary">
                                    <tr>
                                        <td className="sticky left-0 z-10 bg-subtle py-3 pl-4 pr-4 border-r border-line text-xs">
                                            Results from {displayRows.length}{' '}
                                            {groupBy === 'ad'
                                                ? displayRows.length === 1
                                                    ? 'ad'
                                                    : 'ads'
                                                : displayRows.length === 1
                                                  ? 'daily row'
                                                  : 'daily rows'}
                                        </td>
                                        {activeColumns.map((col) => (
                                            <td
                                                key={col.id}
                                                className={`py-3 px-3.5 whitespace-nowrap ${
                                                    col.numeric ? 'text-right tabular-nums' : ''
                                                }`}
                                            >
                                                {col.numeric ? col.format(summary) : '—'}
                                            </td>
                                        ))}
                                    </tr>
                                </tfoot>
                            )}
                        </table>
                    </div>
                )}

                {report && groupBy === 'daily' && (
                    <div className="flex justify-between items-center px-4 py-3 border-t border-line bg-subtle text-sm">
                        <button
                            type="button"
                            className="underline disabled:opacity-40"
                            disabled={offset === 0}
                            onClick={() => {
                                setReport(null);
                                setOffset(Math.max(0, offset - DELIVERY_PAGE_SIZE));
                            }}
                        >
                            Previous results
                        </button>
                        <span className="text-muted">
                            {report.pagination.total} daily records
                        </span>
                        <button
                            type="button"
                            className="underline disabled:opacity-40"
                            disabled={!report.pagination.hasMore}
                            onClick={() => {
                                setReport(null);
                                setOffset(offset + DELIVERY_PAGE_SIZE);
                            }}
                        >
                            Next results
                        </button>
                    </div>
                )}
            </div>

            <ReportColumnsModal
                isOpen={customizerOpen}
                initialColumns={editingView?.columns || columns}
                editingView={editingView}
                defaultSaveMode={customizerSaveMode}
                onClose={() => {
                    setCustomizerOpen(false);
                    setEditingView(null);
                }}
                onApply={(nextCols) => {
                    setColumns(nextCols);
                    if (activeView && !activeView.isBuiltIn) {
                        // Keep active view ID so user sees "Update view" button
                    }
                }}
                onSaveView={handleSaveView}
            />

            <ConfirmationModal
                isOpen={!!deletingView}
                title="Delete saved view?"
                message={`Delete "${deletingView?.name || 'this view'}"? Your Facebook default views will remain available.`}
                confirmText="Delete view"
                cancelText="Keep view"
                onClose={() => setDeletingView(null)}
                onConfirm={confirmDeleteView}
            />
        </div>
    );
}
