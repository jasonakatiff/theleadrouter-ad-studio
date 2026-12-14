import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDown, ArrowUp, Bookmark, Search, X } from 'lucide-react';
import { COLUMN_BY_ID, COLUMN_CATEGORIES, REPORT_COLUMNS } from '../lib/reportViews';

export function ReportColumnsModal({
    isOpen,
    initialColumns,
    editingView = null,
    defaultSaveMode = false,
    onClose,
    onApply,
    onSaveView,
}) {
    const dialogRef = useRef(null);
    const [selected, setSelected] = useState(initialColumns);
    const [search, setSearch] = useState('');
    const [saveAsView, setSaveAsView] = useState(defaultSaveMode || !!editingView);
    const [viewName, setViewName] = useState(editingView?.name || '');
    const [isDefault, setIsDefault] = useState(!!editingView?.is_default);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');

    useEffect(() => {
        if (!isOpen) return;
        setSelected(initialColumns);
        setSearch('');
        setSaveAsView(defaultSaveMode || !!editingView);
        setViewName(editingView?.name || '');
        setIsDefault(!!editingView?.is_default);
        setError('');
        const dialog = dialogRef.current;
        const previous = document.activeElement;
        if (dialog && !dialog.open) dialog.showModal();
        return () => {
            if (dialog?.open) dialog.close();
            previous?.focus?.();
        };
    }, [isOpen, initialColumns, editingView, defaultSaveMode]);

    const filteredByCategory = useMemo(() => {
        const q = search.trim().toLowerCase();
        return COLUMN_CATEGORIES.map((category) => ({
            category,
            columns: REPORT_COLUMNS.filter(
                (col) =>
                    col.category === category &&
                    (!q ||
                        col.label.toLowerCase().includes(q) ||
                        col.category.toLowerCase().includes(q) ||
                        col.id.toLowerCase().includes(q)),
            ),
        })).filter((group) => group.columns.length > 0);
    }, [search]);

    if (!isOpen) return null;

    const toggleColumn = (id) => {
        setSelected((prev) =>
            prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
        );
    };

    const moveColumn = (index, delta) => {
        const target = index + delta;
        if (target < 0 || target >= selected.length) return;
        setSelected((prev) => {
            const copy = [...prev];
            const [moved] = copy.splice(index, 1);
            copy.splice(target, 0, moved);
            return copy;
        });
    };

    const handleSubmit = async (event) => {
        event.preventDefault();
        if (!selected.length) {
            setError('Select at least one column.');
            return;
        }
        if (!saveAsView) {
            onApply(selected);
            onClose();
            return;
        }
        const trimmed = viewName.trim();
        if (!trimmed) {
            setError('Enter a name for this saved view.');
            return;
        }
        setSaving(true);
        setError('');
        try {
            await onSaveView({
                id: editingView?.id || null,
                name: trimmed,
                columns: selected,
                is_default: isDefault,
            });
            onClose();
        } catch (failure) {
            setError(failure.message || 'Could not save reporting view.');
        } finally {
            setSaving(false);
        }
    };

    return (
        <dialog
            ref={dialogRef}
            aria-label="Customize columns and save view"
            onCancel={(event) => {
                if (saving) event.preventDefault();
                else onClose();
            }}
            className="bg-surface text-primary rounded-2xl shadow-2xl p-0 w-[min(920px,96vw)] max-h-[90vh] overflow-hidden backdrop:bg-black/45 backdrop:backdrop-blur-sm"
        >
            <form onSubmit={handleSubmit} className="flex flex-col max-h-[90vh]">
                <header className="flex items-center justify-between gap-4 px-6 py-4 border-b border-line bg-subtle">
                    <div>
                        <h3 className="text-lg font-semibold">
                            {editingView ? `Edit view: ${editingView.name}` : 'Customize columns'}
                        </h3>
                        <p className="text-xs text-secondary mt-0.5">
                            Choose and order the metrics shown in your table, or save them as a
                            reusable view.
                        </p>
                    </div>
                    <button
                        type="button"
                        aria-label="Close customize columns"
                        disabled={saving}
                        onClick={onClose}
                        className="p-1.5 rounded-lg text-muted hover:text-primary hover:bg-surface"
                    >
                        <X size={18} />
                    </button>
                </header>

                <div className="grid md:grid-cols-12 flex-1 min-h-0 overflow-hidden">
                    <div className="md:col-span-7 p-5 overflow-y-auto border-b md:border-b-0 md:border-r border-line space-y-4">
                        <div className="relative">
                            <Search
                                size={15}
                                className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
                            />
                            <input
                                type="search"
                                aria-label="Search metrics"
                                placeholder="Search metrics (e.g. hook, outbound, ROAS, lighting)…"
                                value={search}
                                onChange={(event) => setSearch(event.target.value)}
                                className="w-full pl-9 pr-3 py-2 text-sm border border-line-strong rounded-lg bg-surface focus:ring-2 focus:ring-amber-500"
                            />
                        </div>
                        {filteredByCategory.map((group) => (
                            <div key={group.category} className="space-y-2">
                                <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">
                                    {group.category}
                                </h4>
                                <div className="grid sm:grid-cols-2 gap-1.5">
                                    {group.columns.map((col) => {
                                        const checked = selected.includes(col.id);
                                        return (
                                            <label
                                                key={col.id}
                                                className={`flex items-center gap-2 px-2.5 py-2 rounded-lg text-sm cursor-pointer border ${
                                                    checked
                                                        ? 'border-amber-600/60 bg-brand-soft/60 text-primary'
                                                        : 'border-transparent hover:bg-subtle text-secondary'
                                                }`}
                                            >
                                                <input
                                                    type="checkbox"
                                                    checked={checked}
                                                    onChange={() => toggleColumn(col.id)}
                                                />
                                                <span className="truncate">{col.label}</span>
                                            </label>
                                        );
                                    })}
                                </div>
                            </div>
                        ))}
                        {filteredByCategory.length === 0 && (
                            <p className="text-sm text-muted py-4">
                                No metrics match &ldquo;{search}&rdquo;.
                            </p>
                        )}
                    </div>

                    <div className="md:col-span-5 p-5 overflow-y-auto bg-subtle/50 space-y-3">
                        <div className="flex items-center justify-between">
                            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">
                                Selected columns ({selected.length})
                            </h4>
                            <span className="text-xs text-muted">Ad name stays pinned left</span>
                        </div>
                        <ul className="space-y-1.5">
                            {selected.map((id, index) => {
                                const col = COLUMN_BY_ID[id];
                                if (!col) return null;
                                return (
                                    <li
                                        key={id}
                                        className="flex items-center gap-2 px-3 py-2 rounded-lg bg-surface border border-line text-sm"
                                    >
                                        <span className="flex-1 truncate font-medium">
                                            {col.label}
                                        </span>
                                        <button
                                            type="button"
                                            aria-label={`Move ${col.label} up`}
                                            disabled={index === 0}
                                            onClick={() => moveColumn(index, -1)}
                                            className="p-1 text-muted hover:text-primary disabled:opacity-30"
                                        >
                                            <ArrowUp size={14} />
                                        </button>
                                        <button
                                            type="button"
                                            aria-label={`Move ${col.label} down`}
                                            disabled={index === selected.length - 1}
                                            onClick={() => moveColumn(index, 1)}
                                            className="p-1 text-muted hover:text-primary disabled:opacity-30"
                                        >
                                            <ArrowDown size={14} />
                                        </button>
                                        <button
                                            type="button"
                                            aria-label={`Remove ${col.label}`}
                                            onClick={() => toggleColumn(id)}
                                            className="p-1 text-muted hover:text-danger"
                                        >
                                            <X size={14} />
                                        </button>
                                    </li>
                                );
                            })}
                        </ul>
                        {selected.length === 0 && (
                            <p className="text-xs text-muted">
                                Select metrics from the left panel to add them to your table.
                            </p>
                        )}
                    </div>
                </div>

                <footer className="px-6 py-4 border-t border-line bg-subtle space-y-3">
                    {error && (
                        <p role="alert" className="text-sm text-danger">
                            {error}
                        </p>
                    )}
                    <div className="flex flex-wrap items-center gap-4">
                        <label className="flex items-center gap-2 text-sm font-medium">
                            <input
                                type="checkbox"
                                checked={saveAsView}
                                onChange={(event) => setSaveAsView(event.target.checked)}
                            />
                            <Bookmark size={14} className="text-brand-ink" />
                            {editingView ? 'Save changes to this view' : 'Save as a reusable view'}
                        </label>
                        {saveAsView && (
                            <>
                                <input
                                    type="text"
                                    aria-label="View name"
                                    placeholder="e.g. Video Scaling Check"
                                    maxLength={80}
                                    value={viewName}
                                    onChange={(event) => setViewName(event.target.value)}
                                    className="flex-1 min-w-48 px-3 py-1.5 text-sm border border-line-strong rounded-lg bg-surface focus:ring-2 focus:ring-amber-500"
                                />
                                <label className="flex items-center gap-2 text-xs text-secondary">
                                    <input
                                        type="checkbox"
                                        checked={isDefault}
                                        onChange={(event) => setIsDefault(event.target.checked)}
                                    />
                                    Set as my default view
                                </label>
                            </>
                        )}
                    </div>
                    <div className="flex justify-end gap-3">
                        <button
                            type="button"
                            disabled={saving}
                            onClick={onClose}
                            className="px-4 py-2 text-sm border border-line-strong rounded-lg bg-surface text-secondary hover:text-primary"
                        >
                            Cancel
                        </button>
                        <button
                            type="submit"
                            disabled={saving || selected.length === 0}
                            className="px-4 py-2 text-sm font-medium bg-brand text-white rounded-lg disabled:opacity-40"
                        >
                            {saving
                                ? 'Saving…'
                                : saveAsView
                                  ? editingView
                                      ? 'Update view'
                                      : 'Save & apply view'
                                  : 'Apply columns'}
                        </button>
                    </div>
                </footer>
            </form>
        </dialog>
    );
}
