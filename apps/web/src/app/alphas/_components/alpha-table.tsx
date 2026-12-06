'use client';

import Link from 'next/link';
import { useRef, useState } from 'react';

import { formatDate, formatMetric } from '@/components/data/format';
import type { components } from '@/lib/api/schema';

import { MultiSelectFilter, QuickFilterInput } from './alpha-column-filters';
import type { FilterCond } from './alpha-filter-model';
import { AlphaPaginationFooter } from './alpha-pagination-footer';
import { AlphaSelectColumns, DEFAULT_VISIBLE_COLUMNS } from './alpha-select-columns';

type Alpha = components['schemas']['AlphaResponse'];

export function AlphaTable({
  items,
  isLoading,
  error,
  onRetry,
  activeTab,
  page,
  pages,
  total,
  pageSize,
  onPageChange,
  filters = {},
  onFilterChange = () => {},
  options = {},
}: {
  items: Alpha[] | undefined;
  isLoading: boolean;
  error: unknown;
  onRetry: () => void;
  activeTab: 'unsubmitted' | 'submitted';
  page: number;
  pages: number;
  total: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  filters?: Record<string, FilterCond>;
  onFilterChange?: (field: string, cond: FilterCond | null) => void;
  options?: Record<string, string[]>;
}) {
  const dateColumn =
    activeTab === 'submitted'
      ? { label: 'Date Submitted (EST)', sortClass: 'table__sort--dateSubmitted', getValue: (a: Alpha) => a.updated_at }
      : { label: 'Date Created (EST)', sortClass: 'table__sort--dateCreated', getValue: (a: Alpha) => a.created_at };
  const showStatus = activeTab === 'submitted';

  const [visibleColumns, setVisibleColumns] = useState<Set<string>>(DEFAULT_VISIBLE_COLUMNS);
  const [selectColumnsOpen, setSelectColumnsOpen] = useState(false);
  const selectColumnsRef = useRef<HTMLDivElement>(null);
  const isVisible = (col: string) => visibleColumns.has(col);

  const dateField = activeTab === 'submitted' ? 'date_submitted' : 'date_created';
  const selectedOf = (f: string): string[] => {
    const v = filters[f]?.value;
    return Array.isArray(v) ? (v as string[]) : [];
  };
  const setSelected = (f: string) => (next: string[]) =>
    onFilterChange(f, next.length > 0 ? { field: f, op: 'in', value: next } : null);
  const quick = (f: string, placeholder: string) => (
    <QuickFilterInput field={f} placeholder={placeholder} value={filters[f] ?? null} onChange={(c) => onFilterChange(f, c)} />
  );

  return (
    <div id="alpha-table-container" className="alpha-table-container" style={{ maxWidth: 1606, minWidth: 1308 }}>
      <div className="alphas-list-table competition__honor">
        <div className="ReactTable intro-step-alphas-3 -highlight-focus">
          <div className="rt-table" role="grid">
            <div className="rt-thead -headerGroups" style={{ minWidth: 1315 }}>
              <div className="rt-tr" role="row">
                <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 145, maxWidth: 145 }}>
                  <div
                    ref={selectColumnsRef}
                    className="table__select-columns "
                    onClick={() => setSelectColumnsOpen((v) => !v)}
                    style={{ cursor: 'pointer' }}
                  >
                    <span>Select Columns</span>
                  </div>
                  <AlphaSelectColumns
                    open={selectColumnsOpen}
                    anchorRef={selectColumnsRef}
                    value={visibleColumns}
                    onApply={setVisibleColumns}
                    onClose={() => setSelectColumnsOpen(false)}
                  />
                </div>
                {isVisible('alphaId') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 110, maxWidth: 110 }}>
                    <div className="table__left-content">ID</div>
                  </div>
                )}
                {isVisible('name') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 120, maxWidth: 120 }}>
                    <div className="table__sort table__sort--name">Name<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('type') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 80, maxWidth: 80 }}>
                    <div className="table__sort table__sort--type">Type<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {showStatus && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 90, maxWidth: 90 }}>
                    <div className="table__sort table__sort--status">Status<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('language_settings') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 120, maxWidth: 120 }}>
                    <div className="table__sort table__sort--language">Language<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('dateCreated') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '150 0 auto', width: 150, maxWidth: 150 }}>
                    <div className={`table__sort ${dateColumn.sortClass} table__sort--sort-desc`}>
                      {dateColumn.label}
                      <i aria-hidden="true" className="arrow down icon table__sort-icon" />
                    </div>
                  </div>
                )}
                {isVisible('region_settings') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 80, maxWidth: 80 }}>
                    <div className="table__sort table__sort--region">Region<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('universe_settings') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 120, maxWidth: 120 }}>
                    <div className="table__sort table__sort--universe">Universe<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('sharpe_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 80, maxWidth: 80 }}>
                    <div className="table__sort table__sort--sharpe">Sharpe<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('returns_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 80, maxWidth: 80 }}>
                    <div className="table__sort table__sort--returns">Returns<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('turnover_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 80, maxWidth: 80 }}>
                    <div className="table__sort table__sort--turnover">Turnover<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
                {isVisible('bookSize_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '0 0 auto', width: 110, maxWidth: 110 }}>
                    <div className="table__sort table__sort--bookSize" style={{ whiteSpace: 'nowrap' }}>Book Size<i aria-hidden="true" className="sort icon table__sort-icon" /></div>
                  </div>
                )}
              </div>
            </div>

            <div className="rt-thead -header" style={{ minWidth: 1315 }}>
              <div className="rt-tr" role="row">
                <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '72 0 auto', width: 72, maxWidth: 72 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '73 0 auto', width: 73, maxWidth: 73 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                {isVisible('alphaId') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '110 0 auto', width: 110, maxWidth: 110 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('name') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('type') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {showStatus && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '90 0 auto', width: 90, maxWidth: 90 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('language_settings') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('dateCreated') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '150 0 auto', width: 150, maxWidth: 150 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('region_settings') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('universe_settings') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('sharpe_is') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('returns_is') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('turnover_is') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
                {isVisible('bookSize_is') && (
                  <div className="rt-th rt-resizable-header -cursor-pointer" role="columnheader" tabIndex={-1} style={{ flex: '110 0 auto', width: 110, maxWidth: 110 }}><div className="rt-resizable-header-content" /><div className="rt-resizer" /></div>
                )}
              </div>
            </div>

            <div className="rt-thead -filters" style={{ minWidth: 1315 }}>
              <div className="rt-tr" role="row">
                <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '72 0 auto', width: 72, maxWidth: 72 }} />
                <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '73 0 auto', width: 73, maxWidth: 73 }}>
                  <div className="alphas-list-table__general">
                    <div className="alphas-list-table__general-filter" title="Select Alphas">
                      <div className="ui fitted checkbox">
                        <input className="hidden" readOnly tabIndex={0} type="checkbox" />
                        <label />
                      </div>
                    </div>
                  </div>
                </div>
                {isVisible('alphaId') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '110 0 auto', width: 110, maxWidth: 110 }}>
                    {quick('id', 'Search')}
                  </div>
                )}
                {isVisible('name') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}>
                    {quick('name', 'Search')}
                  </div>
                )}
                {isVisible('type') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                    <MultiSelectFilter id="type" label="Type" options={options.type ?? []} value={selectedOf('type')} onChange={setSelected('type')} />
                  </div>
                )}
                {showStatus && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '90 0 auto', width: 90, maxWidth: 90 }}>
                    <MultiSelectFilter id="status" label="Status" options={options.status ?? []} value={selectedOf('status')} onChange={setSelected('status')} />
                  </div>
                )}
                {isVisible('language_settings') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}>
                    <MultiSelectFilter id="language" label="Language" options={options.language ?? []} value={selectedOf('language')} onChange={setSelected('language')} />
                  </div>
                )}
                {isVisible('dateCreated') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '150 0 auto', width: 150, maxWidth: 150 }}>
                    <div className="form__input form__input--alpha-table">{quick(dateField, 'e.g >= 2026-01-01')}</div>
                  </div>
                )}
                {isVisible('region_settings') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                    <MultiSelectFilter id="region" label="Region" options={options.region ?? []} value={selectedOf('region')} onChange={setSelected('region')} />
                  </div>
                )}
                {isVisible('universe_settings') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}>
                    <MultiSelectFilter id="universe" label="Universe" options={options.universe ?? []} value={selectedOf('universe')} onChange={setSelected('universe')} />
                  </div>
                )}
                {isVisible('sharpe_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                    {quick('sharpe', 'e.g > 1')}
                  </div>
                )}
                {isVisible('returns_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                    {quick('returns', 'e.g > 1')}
                  </div>
                )}
                {isVisible('turnover_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                    {quick('turnover', 'e.g > 1')}
                  </div>
                )}
                {isVisible('bookSize_is') && (
                  <div className="rt-th" role="columnheader" tabIndex={-1} style={{ flex: '110 0 auto', width: 110, maxWidth: 110 }}>
                    {quick('book_size', 'e.g > 1')}
                  </div>
                )}
              </div>
            </div>

            <div className="rt-tbody" style={{ minWidth: 1315 }}>
              {items && items.length > 0 ? (
                items.map((a, idx) => (
                  <div className="rt-tr-group" role="rowgroup" key={a.id}>
                    <div className={`rt-tr ${idx % 2 === 0 ? '-odd' : '-even'}`} role="row">
                      <div className="rt-td" role="gridcell" style={{ flex: '72 0 auto', width: 72, maxWidth: 72 }}>
                        <Link href={`/alphas/${a.id}`} className="alphas-list-table__clickable-icon code-btn block" title="View Code" />
                      </div>
                      <div className="rt-td" role="gridcell" style={{ flex: '73 0 auto', width: 73, maxWidth: 73 }}>
                        <div className="alphas-list-table__clickable-icon checkbox" title="Select Alpha">
                          <div className="ui fitted checkbox">
                            <input className="hidden" readOnly tabIndex={0} type="checkbox" />
                            <label />
                          </div>
                        </div>
                      </div>
                      {isVisible('alphaId') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '110 0 auto', width: 110, maxWidth: 110 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--alphaId">
                            <span className="alpha-id-cell__value">{a.id}</span>
                            <button
                              type="button"
                              className="copy-to-clipboard copy-to-clipboard--alpha-id"
                              title="Copy Alpha ID"
                              onClick={() => {
                                if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                                  navigator.clipboard.writeText(String(a.id));
                                }
                              }}
                            />
                          </div>
                        </div>
                      )}
                      {isVisible('name') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--name">
                            <div>
                              <Link href={`/alphas/${a.id}`} className="hover:underline">
                                {a.name}
                              </Link>
                            </div>
                          </div>
                        </div>
                      )}
                      {isVisible('type') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--type">
                            <div>Regular</div>
                          </div>
                        </div>
                      )}
                      {showStatus && (
                        <div className="rt-td" role="gridcell" style={{ flex: '90 0 auto', width: 90, maxWidth: 90 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--status">
                            <div className={`alphas-list-table__cell-content-status alphas-list-table__cell-content-status--${a.status}`}>
                              {a.status.toUpperCase()}
                            </div>
                          </div>
                        </div>
                      )}
                      {isVisible('language_settings') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--language">
                            <div>EXPRESSION</div>
                          </div>
                        </div>
                      )}
                      {isVisible('dateCreated') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '150 0 auto', width: 150, maxWidth: 150 }}>
                          <div className={`alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--${activeTab === 'submitted' ? 'dateSubmitted' : 'dateCreated'}`}>
                            <div>{formatDate(dateColumn.getValue(a))}</div>
                          </div>
                        </div>
                      )}
                      {isVisible('region_settings') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--region">
                            <div>{a.metrics?.universe?.split('/')[0] ?? 'USA'}</div>
                          </div>
                        </div>
                      )}
                      {isVisible('universe_settings') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '120 0 auto', width: 120, maxWidth: 120 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--text alphas-list-table__cell-content--universe">
                            <div>{a.metrics?.universe?.split('/').pop() ?? ''}</div>
                          </div>
                        </div>
                      )}
                      {isVisible('sharpe_is') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--number alphas-list-table__cell-content--sharpe">
                            <div>{formatMetric(a.metrics?.sharpe)}</div>
                          </div>
                        </div>
                      )}
                      {isVisible('returns_is') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--number alphas-list-table__cell-content--returns">
                            <div>{formatMetric(a.metrics?.returns, 'percent')}</div>
                          </div>
                        </div>
                      )}
                      {isVisible('turnover_is') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '80 0 auto', width: 80, maxWidth: 80 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--number alphas-list-table__cell-content--turnover">
                            <div>{formatMetric(a.metrics?.turnover, 'percent')}</div>
                          </div>
                        </div>
                      )}
                      {isVisible('bookSize_is') && (
                        <div className="rt-td" role="gridcell" style={{ flex: '110 0 auto', width: 110, maxWidth: 110 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--number alphas-list-table__cell-content--bookSize">
                            <div>{formatMetric(a.metrics?.book_size)}</div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                ))
              ) : (
                !isLoading && (
                  <div className="rt-noData" style={{ padding: '32px', textAlign: 'center', color: '#666' }}>
                    Chưa có alpha nào
                  </div>
                )
              )}
            </div>

            {isLoading && (
              <div className="-loading -active">
                <div className="-loading-inner">Loading...</div>
              </div>
            )}
          </div>

          <AlphaPaginationFooter page={page} pages={pages} total={total} pageSize={pageSize} onPageChange={onPageChange} />

          {Boolean(error) && (
            <div className="p-4 text-center text-red-500" role="alert">
              <p>Có lỗi khi tải danh sách alpha</p>
              <button
                type="button"
                className="button button--secondary mt-2"
                onClick={onRetry}
              >
                <span>Thử lại</span>
              </button>
            </div>
          )}
        </div>
      </div>
      <div className="alpha-table__lists--not-available" />
    </div>
  );
}
