import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from 'react';

import { CloseIcon, TableIcon } from './Icons';
import { EmptyState, ErrorState, LoadingState } from './StateViews';

export type SortDirection = 'asc' | 'desc';

export interface DataTableColumn<T> {
  id: string;
  header: string;
  sortable?: boolean;
  align?: 'left' | 'center' | 'right';
  width?: string;
  hideOnCompact?: boolean;
  cell: (row: T) => ReactNode;
}

export interface DataTableFilterOption {
  value: string;
  label: string;
  count?: number;
}

export interface DataTableFilter {
  id: string;
  label: string;
  value: string;
  placeholder?: string;
  options: readonly DataTableFilterOption[];
  onChange: (value: string) => void;
}

export interface DataTableProps<T> {
  columns: readonly DataTableColumn<T>[];
  rows: readonly T[];
  getRowKey: (row: T) => string | number;
  ariaLabel?: string;

  // Recherche debouncée
  searchValue?: string;
  onSearchChange?: (value: string) => void;
  searchPlaceholder?: string;
  searchDebounceMs?: number;

  // Filtres déclaratifs (ex. statut, canal_source)
  filters?: readonly DataTableFilter[];
  onResetFilters?: () => void;
  toolbarExtra?: ReactNode;

  // Tri serveur
  sortBy?: string | null;
  sortDir?: SortDirection;
  onSortChange?: (columnId: string, nextDir: SortDirection) => void;

  // Pagination serveur
  page: number;
  pageSize: number;
  total: number;
  totalPages?: number;
  pageSizeOptions?: readonly number[];
  onPageChange: (page: number) => void;
  onPageSizeChange?: (pageSize: number) => void;

  // Interaction ligne
  onRowClick?: (row: T) => void;
  selectedRowKey?: string | number | null;

  // États
  isLoading?: boolean;
  isFetching?: boolean;
  loadingLabel?: string;
  error?: string | null;
  onRetry?: () => void;
  emptyTitle?: string;
  emptyDescription?: string;
  filteredEmptyTitle?: string;
  filteredEmptyDescription?: string;
  className?: string;
}

export function DataTable<T>({
  columns,
  rows,
  getRowKey,
  ariaLabel = 'Tableau de données',
  searchValue = '',
  onSearchChange,
  searchPlaceholder = 'Rechercher…',
  searchDebounceMs = 250,
  filters = [],
  onResetFilters,
  toolbarExtra,
  sortBy = null,
  sortDir = 'desc',
  onSortChange,
  page,
  pageSize,
  total,
  totalPages: totalPagesProp,
  pageSizeOptions,
  onPageChange,
  onPageSizeChange,
  onRowClick,
  selectedRowKey = null,
  isLoading = false,
  isFetching = false,
  loadingLabel = 'Chargement des résultats…',
  error = null,
  onRetry,
  emptyTitle = 'Aucun élément disponible',
  emptyDescription = 'Aucune donnée n’est encore enregistrée dans cette vue.',
  filteredEmptyTitle = 'Aucun résultat pour ces filtres',
  filteredEmptyDescription = 'Essayez d’élargir votre recherche ou de réinitialiser les filtres.',
  className,
}: DataTableProps<T>) {
  const [draftSearch, setDraftSearch] = useState(searchValue);
  const [lastSyncedSearch, setLastSyncedSearch] = useState(searchValue);
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Synchronise le champ si le parent réinitialise `searchValue` explicitement.
  if (searchValue !== lastSyncedSearch) {
    setLastSyncedSearch(searchValue);
    setDraftSearch(searchValue);
  }

  useEffect(() => {
    return () => {
      if (debounceTimerRef.current !== null) {
        clearTimeout(debounceTimerRef.current);
      }
    };
  }, []);

  const computedTotalPages =
    totalPagesProp !== undefined
      ? Math.max(0, totalPagesProp)
      : total > 0
        ? Math.ceil(total / Math.max(1, pageSize))
        : 0;

  const hasActiveSearch = searchValue.trim().length > 0 || draftSearch.trim().length > 0;
  const hasActiveFilterSelect = filters.some((filter) => filter.value.trim().length > 0);
  const hasActiveFilters = hasActiveSearch || hasActiveFilterSelect;

  const startItem = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const endItem = total === 0 ? 0 : Math.min(total, (page - 1) * pageSize + rows.length);

  function cancelPendingSearch() {
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
  }

  function handleSearchInput(nextValue: string) {
    setDraftSearch(nextValue);
    if (!onSearchChange) return;
    cancelPendingSearch();
    if (searchDebounceMs <= 0) {
      setLastSyncedSearch(nextValue);
      onSearchChange(nextValue);
      return;
    }
    debounceTimerRef.current = setTimeout(() => {
      debounceTimerRef.current = null;
      setLastSyncedSearch(nextValue);
      onSearchChange(nextValue);
    }, searchDebounceMs);
  }

  function handleClearSearch() {
    cancelPendingSearch();
    setDraftSearch('');
    setLastSyncedSearch('');
    onSearchChange?.('');
  }

  function handleResetAll() {
    cancelPendingSearch();
    setDraftSearch('');
    setLastSyncedSearch('');
    if (onResetFilters) {
      onResetFilters();
      return;
    }
    onSearchChange?.('');
    for (const filter of filters) {
      if (filter.value !== '') {
        filter.onChange('');
      }
    }
  }

  function handleSortHeaderClick(columnId: string) {
    if (!onSortChange) return;
    const nextDir: SortDirection = sortBy === columnId && sortDir === 'desc' ? 'asc' : 'desc';
    onSortChange(columnId, nextDir);
  }

  function handleRowKeyDown(event: KeyboardEvent<HTMLTableRowElement>, row: T) {
    if (!onRowClick) return;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onRowClick(row);
    }
  }

  const rootClass = ['data-table', className].filter(Boolean).join(' ');

  return (
    <div className={rootClass}>
      {onSearchChange || filters.length > 0 || toolbarExtra ? (
        <div className="data-table__toolbar">
          {onSearchChange ? (
            <div className="data-table__search">
              <label className="sr-only" htmlFor="data-table-search-input">
                {searchPlaceholder}
              </label>
              <input
                id="data-table-search-input"
                type="search"
                className="data-table__search-input"
                value={draftSearch}
                placeholder={searchPlaceholder}
                onChange={(event) => {
                  handleSearchInput(event.target.value);
                }}
              />
              {draftSearch.length > 0 ? (
                <button
                  type="button"
                  className="data-table__search-clear"
                  aria-label="Effacer la recherche"
                  onClick={handleClearSearch}
                >
                  <CloseIcon size={14} />
                </button>
              ) : null}
            </div>
          ) : null}

          {filters.length > 0 ? (
            <div className="data-table__filters">
              {filters.map((filter) => (
                <div key={filter.id} className="data-table__filter">
                  <label htmlFor={`dt-filter-${filter.id}`}>{filter.label}</label>
                  <select
                    id={`dt-filter-${filter.id}`}
                    className="data-table__select"
                    value={filter.value}
                    onChange={(event) => {
                      filter.onChange(event.target.value);
                    }}
                  >
                    <option value="">{filter.placeholder ?? 'Tous'}</option>
                    {filter.options.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.count !== undefined
                          ? `${opt.label} (${String(opt.count)})`
                          : opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
            </div>
          ) : null}

          <div className="data-table__meta-bar">
            <span className="data-table__count" aria-live="polite">
              <strong>{total}</strong> résultat{total > 1 ? 's' : ''}
              {isFetching && !isLoading ? (
                <span className="data-table__sync-pill">Actualisation…</span>
              ) : null}
            </span>
            <div className="data-table__meta-actions">
              {hasActiveFilters ? (
                <button type="button" className="btn btn--ghost btn--sm" onClick={handleResetAll}>
                  Réinitialiser les filtres
                </button>
              ) : null}
              {toolbarExtra}
            </div>
          </div>
        </div>
      ) : null}

      {isLoading && rows.length === 0 ? (
        <LoadingState label={loadingLabel} compact />
      ) : error ? (
        <ErrorState title="Erreur de chargement" message={error} onRetry={onRetry} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<TableIcon size={20} />}
          title={hasActiveFilters ? filteredEmptyTitle : emptyTitle}
          description={hasActiveFilters ? filteredEmptyDescription : emptyDescription}
          action={
            hasActiveFilters ? (
              <button type="button" className="btn btn--secondary btn--sm" onClick={handleResetAll}>
                Réinitialiser les filtres
              </button>
            ) : undefined
          }
        />
      ) : (
        <>
          <div
            className={`data-table__scroll${isFetching ? ' is-fetching' : ''}`}
            role="region"
            aria-label={ariaLabel}
          >
            <table className="data-table__table">
              <thead>
                <tr>
                  {columns.map((col) => {
                    const isSorted = sortBy === col.id;
                    const ariaSort: 'ascending' | 'descending' | 'none' | undefined = col.sortable
                      ? isSorted
                        ? sortDir === 'asc'
                          ? 'ascending'
                          : 'descending'
                        : 'none'
                      : undefined;
                    const thClasses = [
                      col.align ? `data-table__cell--${col.align}` : '',
                      col.hideOnCompact ? 'data-table__col--hide-compact' : '',
                    ]
                      .filter(Boolean)
                      .join(' ');

                    return (
                      <th
                        key={col.id}
                        scope="col"
                        aria-sort={ariaSort}
                        className={thClasses || undefined}
                        style={col.width ? { width: col.width } : undefined}
                      >
                        {col.sortable && onSortChange ? (
                          <button
                            type="button"
                            className={`data-table__sort-btn${isSorted ? ' is-active' : ''}`}
                            onClick={() => {
                              handleSortHeaderClick(col.id);
                            }}
                          >
                            <span>{col.header}</span>
                            <span className="data-table__sort-indicator" aria-hidden="true">
                              {isSorted ? (sortDir === 'asc' ? '↑' : '↓') : '↕'}
                            </span>
                          </button>
                        ) : (
                          col.header
                        )}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const key = getRowKey(row);
                  const isSelected = selectedRowKey !== null && selectedRowKey === key;
                  const rowClasses = [
                    onRowClick ? 'data-table__row--clickable' : '',
                    isSelected ? 'is-selected' : '',
                  ]
                    .filter(Boolean)
                    .join(' ');

                  return (
                    <tr
                      key={key}
                      className={rowClasses || undefined}
                      tabIndex={onRowClick ? 0 : undefined}
                      aria-selected={onRowClick ? isSelected : undefined}
                      onClick={
                        onRowClick
                          ? () => {
                              onRowClick(row);
                            }
                          : undefined
                      }
                      onKeyDown={
                        onRowClick
                          ? (event) => {
                              handleRowKeyDown(event, row);
                            }
                          : undefined
                      }
                    >
                      {columns.map((col) => {
                        const tdClasses = [
                          col.align ? `data-table__cell--${col.align}` : '',
                          col.hideOnCompact ? 'data-table__col--hide-compact' : '',
                        ]
                          .filter(Boolean)
                          .join(' ');
                        return (
                          <td key={col.id} className={tdClasses || undefined}>
                            {col.cell(row)}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <nav className="data-table__pagination" aria-label="Pagination du tableau">
            <div className="data-table__page-info">
              <span>
                {startItem}–{endItem} sur {total}
              </span>
              {pageSizeOptions && onPageSizeChange ? (
                <label className="data-table__page-size">
                  <span>Par page</span>
                  <select
                    className="data-table__select data-table__select--compact"
                    value={String(pageSize)}
                    onChange={(event) => {
                      onPageSizeChange(Number(event.target.value));
                    }}
                  >
                    {pageSizeOptions.map((size) => (
                      <option key={size} value={String(size)}>
                        {size}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
            </div>

            <div className="data-table__page-controls">
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                disabled={page <= 1}
                onClick={() => {
                  onPageChange(Math.max(1, page - 1));
                }}
              >
                Précédent
              </button>
              <span className="data-table__page-num">
                Page {page} / {Math.max(1, computedTotalPages)}
              </span>
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                disabled={computedTotalPages === 0 || page >= computedTotalPages}
                onClick={() => {
                  onPageChange(page + 1);
                }}
              >
                Suivant
              </button>
            </div>
          </nav>
        </>
      )}
    </div>
  );
}
