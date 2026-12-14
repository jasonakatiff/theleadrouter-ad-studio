import { useId, useMemo, useState } from 'react';

export interface SearchableSelectOption {
  id: string;
  label: string;
  subtitle?: string;
}

export interface SearchableSelectProps {
  options: ReadonlyArray<SearchableSelectOption>;
  value: string | null;
  onChange: (id: string | null) => void;
  label?: string;
  placeholder?: string;
  emptyMessage?: string;
  disabled?: boolean;
  loading?: boolean;
  required?: boolean;
  clearable?: boolean;
  error?: string | null;
  id?: string;
}

export function SearchableSelect({
  options,
  value,
  onChange,
  label = 'Select option',
  placeholder = 'Search options',
  emptyMessage = 'No matching options',
  disabled = false,
  loading = false,
  required = false,
  clearable = true,
  error = null,
  id,
}: SearchableSelectProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const listboxId = `${inputId}-listbox`;

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(-1);

  const selectedOption = useMemo(
    () => options.find((option) => option.id === value) ?? null,
    [options, value],
  );

  const filtered = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    if (normalizedQuery.length === 0) {
      return options;
    }
    return options.filter((option) => {
      const searchable = `${option.label} ${option.subtitle ?? ''}`.toLowerCase();
      return searchable.includes(normalizedQuery);
    });
  }, [options, query]);

  const selectOption = (nextId: string | null) => {
    onChange(nextId);
    setOpen(false);
    setQuery('');
    setActiveIndex(-1);
  };

  const closeMenu = () => {
    setOpen(false);
    setQuery('');
    setActiveIndex(-1);
  };

  const activeOption =
    activeIndex >= 0 && activeIndex < filtered.length ? filtered[activeIndex] : undefined;

  return (
    <div
      className="relative"
      onBlur={(event) => {
        const nextFocused = event.relatedTarget;
        if (!(nextFocused instanceof Node) || !event.currentTarget.contains(nextFocused)) {
          closeMenu();
        }
      }}
    >
      <label htmlFor={inputId} className="block text-sm font-medium text-secondary mb-2">
        {label}
        {required ? ' *' : ''}
      </label>

      <div className="flex items-center gap-2">
        <input
          id={inputId}
          type="text"
          role="combobox"
          aria-label={label}
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-activedescendant={activeOption ? `${inputId}-option-${activeIndex}` : undefined}
          aria-invalid={Boolean(error)}
          autoComplete="off"
          disabled={disabled || loading}
          placeholder={loading ? 'Loading options' : placeholder}
          value={open ? query : (selectedOption?.label ?? '')}
          onFocus={() => {
            setOpen(true);
            setQuery('');
            setActiveIndex(filtered.length > 0 ? 0 : -1);
          }}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
            setActiveIndex(0);
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.preventDefault();
              closeMenu();
              return;
            }
            if (event.key === 'ArrowDown') {
              event.preventDefault();
              setOpen(true);
              setActiveIndex((prev) =>
                filtered.length === 0 ? -1 : Math.min(prev + 1, filtered.length - 1),
              );
              return;
            }
            if (event.key === 'ArrowUp') {
              event.preventDefault();
              setActiveIndex((prev) => (filtered.length === 0 ? -1 : Math.max(0, prev - 1)));
              return;
            }
            if (event.key === 'Enter' && open && activeOption) {
              event.preventDefault();
              selectOption(activeOption.id);
            }
          }}
          className={`w-full px-4 py-2 border rounded-lg bg-panel text-foreground focus:ring-2 focus:ring-amber-500 ${
            error ? 'border-red-500' : 'border-line-strong'
          }`}
        />

        {clearable && value !== null && !disabled && !loading && (
          <button
            type="button"
            onClick={() => selectOption(null)}
            aria-label={`Clear ${label}`}
            className="px-2 py-1 text-muted hover:text-foreground rounded"
          >
            ×
          </button>
        )}
      </div>

      {open && !loading && !disabled && (
        <ul
          id={listboxId}
          role="listbox"
          aria-label={label}
          className="absolute z-30 mt-1 max-h-60 w-full overflow-auto rounded-lg border border-line bg-panel shadow-lg"
        >
          {filtered.map((option, index) => (
            <li
              id={`${inputId}-option-${index}`}
              key={option.id}
              role="option"
              aria-selected={value === option.id}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => selectOption(option.id)}
              className={`cursor-pointer px-4 py-2 hover:bg-brand-soft ${
                activeIndex === index ? 'bg-brand-soft' : ''
              }`}
            >
              <div className="text-sm font-medium text-foreground">{option.label}</div>
              {option.subtitle && (
                <div className="text-xs text-muted">{option.subtitle}</div>
              )}
            </li>
          ))}
          {filtered.length === 0 && (
            <li className="p-3 text-sm text-muted">{emptyMessage}</li>
          )}
        </ul>
      )}

      {error && <p className="mt-1 text-sm text-danger">{error}</p>}
    </div>
  );
}
