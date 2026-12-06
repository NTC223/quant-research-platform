'use client';

import { useState } from 'react';
import Link from 'next/link';

import { useAlphaFilterOptions, useAlphaList } from '@/lib/api/queries/alphas';
import { useCurrentUser } from '@/lib/use-current-user';

import { AlphaFilterBuilder } from './_components/alpha-filter-builder';
import { describeCond, type FilterCond, serializeFilters } from './_components/alpha-filter-model';
import { AlphaTable } from './_components/alpha-table';

const PAGE_SIZE = 20;

export default function AlphasPage() {
  const { isLoading: authLoading } = useCurrentUser();
  const [page, setPage] = useState(1);
  const [activeTab, setActiveTab] = useState<'unsubmitted' | 'submitted'>('unsubmitted');
  const [filterPanelOpen, setFilterPanelOpen] = useState(false);

  const [panelFilters, setPanelFilters] = useState<FilterCond[]>([]);
  const [columnFilters, setColumnFilters] = useState<Record<string, FilterCond>>({});
  const activeFilters = [...panelFilters, ...Object.values(columnFilters)];
  const filterOptions = useAlphaFilterOptions();

  const setColumnFilter = (field: string, cond: FilterCond | null) => {
    setColumnFilters((prev) => {
      if (cond === null) {
        if (!(field in prev)) return prev;
        const { [field]: _removed, ...rest } = prev;
        return rest;
      }
      return { ...prev, [field]: cond };
    });
    setPage(1);
  };

  const query = useAlphaList({
    page,
    size: PAGE_SIZE,
    submitted: activeTab === 'submitted',
    filters: serializeFilters(activeFilters),
  });

  return (
    <div className="alphas-container">
      <div id="alpha-menu" className="alpha-menu">
        <div className="ui grid">
          <div className="sixteen wide computer column alpha-menu__grid">
            <div className="menu">
              <div className="menu-top menu-top--mobile-selected">
                <div className="menu-top__content">
                  <div className="alphas__submenu-content-title">
                    <h2 className="alphas__submenu-title">
                      <span className="alphas__title-icon">α</span>
                      <span> Alphas</span>
                    </h2>
                  </div>
                  <ul className="intro-step-alphas-1 menu-top__list introjs-showElement introjs-relativePosition">
                    <li className="alphas menu-top__item">
                      <button
                        type="button"
                        className={`menu-top__item-btn menu-top__item-btn--link${activeTab === 'unsubmitted' ? ' menu-top__item-btn--active' : ''}`}
                        onClick={() => {
                          setActiveTab('unsubmitted');
                          setColumnFilter('date_submitted', null);
                          setPage(1);
                        }}
                      >
                        Unsubmitted
                      </button>
                    </li>
                    <li className="alphas menu-top__item">
                      <button
                        type="button"
                        className={`menu-top__item-btn menu-top__item-btn--link${activeTab === 'submitted' ? ' menu-top__item-btn--active' : ''}`}
                        onClick={() => {
                          setActiveTab('submitted');
                          setColumnFilter('date_created', null);
                          setPage(1);
                        }}
                      >
                        Submitted
                      </button>
                    </li>
                  </ul>
                </div>
              </div>

              <div className="menu-bottom">
                <div className="menu-bottom__submenu-bottom">
                  <div className="pagination-page-size-control">
                    <span>Page size</span>
                    <input
                      className="pagination-page-size-control-num"
                      min={1}
                      max={100}
                      type="number"
                      value={PAGE_SIZE}
                      name="pageSize"
                      readOnly
                    />
                    <span>out of</span>&nbsp;{query.data?.pages ?? 1}
                  </div>
                  <div className="menu-bottom__filter-actions">
                    <div className="menu-bottom__filter-actions-list">
                      <div className="filters-list" style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                        {panelFilters.map((c, i) => (
                          <span
                            key={`${c.field}-${i}`}
                            data-testid="filter-chip"
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, background: '#e9ebed', borderRadius: 12, padding: '2px 10px', fontSize: 12 }}
                          >
                            {describeCond(c)}
                            <button
                              type="button"
                              aria-label={`Remove filter ${describeCond(c)}`}
                              onClick={() => {
                                setPanelFilters((prev) => prev.filter((_, j) => j !== i));
                                setPage(1);
                              }}
                              style={{ border: 0, background: 'none', cursor: 'pointer', fontWeight: 700 }}
                            >
                              ×
                            </button>
                          </span>
                        ))}
                      </div>
                    </div>
                    <button
                      className="intro-step-alphas-2 menu-bottom__custom-filter-button"
                      type="button"
                      onClick={() => setFilterPanelOpen((v) => !v)}
                    >
                      <span>Filter</span>
                    </button>
                  </div>
                </div>

                <AlphaFilterBuilder
                  open={filterPanelOpen}
                  options={filterOptions.data}
                  onAdd={(c) => {
                    setPanelFilters((prev) => [...prev, c]);
                    setPage(1);
                  }}
                  onReset={() => {
                    setPanelFilters([]);
                    setColumnFilters({});
                    setPage(1);
                  }}
                />
              </div>
            </div>
          </div>
        </div>
      </div>

      <section className="alphas">
        <div>
          <div>
            <AlphaTable
              items={query.data?.items}
              isLoading={query.isLoading || authLoading}
              error={query.error}
              onRetry={() => query.refetch()}
              activeTab={activeTab}
              page={query.data?.page ?? page}
              pages={query.data?.pages ?? 1}
              total={query.data?.total ?? 0}
              pageSize={PAGE_SIZE}
              onPageChange={setPage}
              filters={columnFilters}
              onFilterChange={setColumnFilter}
              options={filterOptions.data}
            />
          </div>
        </div>
      </section>
    </div>
  );
}
