'use client';

import { useMemo, useState } from 'react';
import { OperatorDetailBlockView } from './operator-detail-block';
import type { OperatorCatalogEntry } from './operator-catalog';

type SortField = 'definition' | 'description';
type SortDir = 'asc' | 'desc';

interface OperatorTableProps {
  category: string;
  entries: OperatorCatalogEntry[];
}

export function OperatorTable({ category, entries }: OperatorTableProps) {
  const [sortField, setSortField] = useState<SortField>('definition');
  const [sortDir, setSortDir] = useState<SortDir>('asc');
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());

  const sorted = useMemo(() => {
    const copy = [...entries];
    copy.sort((a, b) => {
      const cmp = a[sortField].localeCompare(b[sortField]);
      return sortDir === 'asc' ? cmp : -cmp;
    });
    return copy;
  }, [entries, sortField, sortDir]);

  function toggleSort(field: SortField) {
    if (sortField === field) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDir('asc');
    }
  }

  function toggleExpanded(name: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  function sortIcon(field: SortField) {
    if (sortField !== field) return 'sort icon table__sort-icon';
    return sortDir === 'asc' ? 'arrow up icon table__sort-icon' : 'arrow down icon table__sort-icon';
  }

  function headerSortClass(field: SortField, base: string) {
    if (sortField !== field) return base;
    return `${base} table__sort--sort-${sortDir}`;
  }

  return (
    <div>
      <h2>{category}</h2>
      <div className="operator-table">
        <div className="block-table-container data-table__container">
          <div className="ReactTable block-table-wrapper -highlight">
            <div className="rt-table block-table" role="grid">
              <div className="rt-thead -headerGroups">
                <div className="rt-tr" role="row">
                  <div
                    className="rt-th -cursor-pointer"
                    role="columnheader"
                    style={{ width: 60, flex: '60 0 auto', background: 'inherit' }}
                    onClick={() => toggleSort('definition')}
                  >
                    <div className={headerSortClass('definition', 'table__sort table__sort--definition')}>
                      Operator
                      <i aria-hidden="true" className={sortIcon('definition')} />
                    </div>
                  </div>
                  <div
                    className="rt-th -cursor-pointer"
                    role="columnheader"
                    style={{ width: 200, flex: '200 0 auto', background: 'inherit' }}
                    onClick={() => toggleSort('description')}
                  >
                    <div className={headerSortClass('description', 'table__sort table__sort--description')}>
                      Description
                      <i aria-hidden="true" className={sortIcon('description')} />
                    </div>
                  </div>
                </div>
              </div>
              <div className="rt-thead -header">
                <div className="rt-tr" role="row">
                  <div
                    className={`rt-th${sortField === 'definition' ? ` -sort-${sortDir}` : ''} -cursor-pointer`}
                    role="columnheader"
                    style={{ width: 60, flex: '60 0 auto', background: 'inherit' }}
                  >
                    definition
                  </div>
                  <div
                    className={`rt-th${sortField === 'description' ? ` -sort-${sortDir}` : ''} -cursor-pointer`}
                    role="columnheader"
                    style={{ width: 200, flex: '200 0 auto', background: 'inherit' }}
                  >
                    description
                  </div>
                </div>
              </div>
              <div className="rt-tbody">
                {sorted.map((entry, idx) => {
                  const parity = idx % 2 === 0 ? '-odd' : '-even';
                  const hasDetail = entry.detail !== null;
                  const isExpanded = hasDetail && expanded.has(entry.name);
                  return (
                    <div className="rt-tr-group" role="rowgroup" key={entry.name}>
                      <div className={`rt-tr ${parity}`} role="row">
                        <div className="rt-td rt-td--definition" role="gridcell" style={{ flex: '60 0 auto', width: 60 }}>
                          <div
                            className="operator-explorer__definition-content operator-explorer__definition-content--with-wrapping"
                            id={entry.name}
                          >
                            {entry.definition}
                            <div>
                              <div className="ui grey tiny label operator-explorer__scope-label">base</div>
                            </div>
                          </div>
                        </div>
                        <div className="rt-td rt-td--description" role="gridcell" style={{ flex: '200 0 auto', width: 200 }}>
                          <div className="alphas-list-table__cell-content alphas-list-table__cell-content--with-wrapping">
                            {entry.description}
                            {hasDetail && (
                              <div className="operator-explorer__expanded-toggle-container">
                                <button
                                  className="operator-explorer__expanded-toggle"
                                  onClick={() => toggleExpanded(entry.name)}
                                >
                                  <span>{isExpanded ? 'Show less' : 'Show more'}</span>
                                </button>
                              </div>
                            )}
                          </div>
                        </div>
                      </div>
                      {isExpanded && entry.detail && (
                        <div className={`rt-tr ${parity} -padRow`} role="row">
                          <div className="operator-explorer__description">
                            <div>
                              {entry.detail.map((block, i) => (
                                <OperatorDetailBlockView key={i} block={block} blockKey={`${entry.name}-${i}`} />
                              ))}
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
