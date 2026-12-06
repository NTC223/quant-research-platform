'use client';

import { useMemo, useState } from 'react';

import { useDataFields } from '@/lib/api/queries/data-catalog';

const DEFAULT_PAGE_SIZE = 20;

const LABEL_STYLE = { display: 'flex', flexDirection: 'column', gap: 6, fontSize: 12 } as const;
const INPUT_STYLE = {
  height: 32,
  boxSizing: 'border-box',
  padding: '0 8px',
  border: '1px solid #aaa',
  borderRadius: 3,
  backgroundColor: '#fff',
  color: '#222',
  fontFamily: 'inherit', fontSize: 12,
} as const;
const PAGER_BTN = {
  minWidth: 28,
  padding: '4px 8px',
  border: 0,
  borderRadius: 3,
  fontFamily: 'inherit', fontSize: 12,
  fontWeight: 700,
} as const;
const CELL = { padding: '8px 10px', verticalAlign: 'middle', color: '#222' } as const;

const MAX_SUGGESTIONS = 6;

function suggest<T extends { name: string }>(fields: T[], query: string): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const head = fields.filter((f) => f.name.toLowerCase().startsWith(q));
  const rest = fields.filter((f) => !f.name.toLowerCase().startsWith(q) && f.name.toLowerCase().includes(q));
  return [...head, ...rest].slice(0, MAX_SUGGESTIONS);
}

function SuggestionList({
  items,
  onPick,
}: {
  items: { name: string; category: string }[];
  onPick: (name: string) => void;
}) {
  if (items.length === 0) return null;
  return (
    <ul
      data-testid="data-suggestions"
      role="listbox"
      style={{
        position: 'absolute',
        top: '100%',
        left: 0,
        right: 0,
        zIndex: 50,
        margin: '2px 0 0',
        padding: 0,
        listStyle: 'none',
        background: '#fff',
        color: '#222',
        border: '1px solid #cdd5db',
        borderRadius: 3,
        boxShadow: '0 4px 12px rgba(0,0,0,0.15)',
        fontSize: 12,
        textAlign: 'left',
      }}
    >
      {items.map((f) => (
        <li
          key={f.name}
          role="option"
          aria-selected={false}
          onMouseDown={(e) => {
            e.preventDefault();
            onPick(f.name);
          }}
          style={{ padding: '7px 10px', cursor: 'pointer', display: 'flex', justifyContent: 'space-between', gap: 12 }}
          onMouseEnter={(e) => (e.currentTarget.style.background = '#eef3f7')}
          onMouseLeave={(e) => (e.currentTarget.style.background = '')}
        >
          <span>{f.name}</span>
          <span style={{ color: '#7b8f9d' }}>{f.category}</span>
        </li>
      ))}
    </ul>
  );
}

function pageItems(page: number, pages: number): (number | 'gap')[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const set = new Set([1, 2, page - 1, page, page + 1, pages]);
  const nums = [...set].filter((n) => n >= 1 && n <= pages).sort((a, b) => a - b);
  const out: (number | 'gap')[] = [];
  nums.forEach((n, i) => {
    if (i > 0 && n - nums[i - 1] > 1) out.push('gap');
    out.push(n);
  });
  return out;
}

export function DataExplorerContent() {
  const [searchQuery, setSearchQuery] = useState('');

  const [view, setView] = useState<'home' | 'fields'>('home');
  const [category, setCategory] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState('All');
  const [fieldSearch, setFieldSearch] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [categoriesOpen, setCategoriesOpen] = useState(false);
  const [heroFocus, setHeroFocus] = useState(false);
  const [fieldFocus, setFieldFocus] = useState(false);

  const { data, isLoading, isError } = useDataFields();
  const categories = data?.categories ?? [];
  const allFields = useMemo(() => data?.fields ?? [], [data]);
  const types = useMemo(() => ['All', ...Array.from(new Set(allFields.map((f) => f.type))).sort()], [allFields]);

  const heroSuggestions = useMemo(() => suggest(allFields, searchQuery), [allFields, searchQuery]);
  const fieldSuggestions = useMemo(() => suggest(allFields, fieldSearch), [allFields, fieldSearch]);

  const filtered = useMemo(() => {
    const q = fieldSearch.trim().toLowerCase();
    return allFields.filter(
      (f) =>
        (!category || f.category === category) &&
        (typeFilter === 'All' || f.type === typeFilter) &&
        (!q || f.name.toLowerCase().includes(q) || (f.description ?? '').toLowerCase().includes(q)),
    );
  }, [allFields, category, typeFilter, fieldSearch]);
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const rows = filtered.slice((page - 1) * pageSize, page * pageSize);

  function openFields(next: { category?: string | null; search?: string }) {
    setCategory(next.category ?? null);
    setFieldSearch(next.search ?? '');
    setTypeFilter('All');
    setPage(1);
    setCategoriesOpen(false);
    setView('fields');
  }

  return (
    <div className="app-data">
      <section className="data__page">
        <div className="data__container">
          <div className="data-main data-main__main-page">
            {view === 'home' ? (
              <>
                <div className="data__hero-section">
                  <h1 className="data__header-title">
                    <span>What data do you want to find?</span>
                  </h1>
                  <form
                    className="data-search data-search--active"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (searchQuery.trim()) openFields({ search: searchQuery.trim() });
                    }}
                  >
                    <div className="data-search__input-wrapper">
                      <div data-testid="data-search" className="ui left icon input data-search__search-input">
                        <input
                          placeholder="Search by field name or description"
                          id="data-search"
                          type="search"
                          autoComplete="off"
                          value={searchQuery}
                          style={{ fontSize: 13, height: 42, boxSizing: 'border-box' }}
                          onChange={(e) => setSearchQuery(e.target.value)}
                          onFocus={() => setHeroFocus(true)}
                          onBlur={() => setHeroFocus(false)}
                        />
                        <i aria-hidden="true" className="search icon" />
                      </div>
                      {heroFocus && (
                        <SuggestionList items={heroSuggestions} onPick={(name) => openFields({ search: name })} />
                      )}
                    </div>
                    <button
                      data-testid="data-search-button"
                      className={`ui ${!searchQuery.trim() ? 'disabled' : ''} button data-search__button`}
                      disabled={!searchQuery.trim()}
                      tabIndex={!searchQuery.trim() ? -1 : 0}
                      type="submit"
                    >
                      <span>Search</span>
                    </button>
                  </form>

                  <div className="data-main__browse-buttons-section">
                    <button className="ui button button--primary" onClick={() => openFields({})}>
                      <span>Browse all fields</span>
                    </button>
                    <button
                      className="ui button data-main__category-button"
                      onClick={() => setCategoriesOpen(true)}
                    >
                      <span>Browse by category</span>
                    </button>
                  </div>
                </div>

                <div className="data-main__section data-main__section--categories">
                  <div className="data-main__section-header">
                    <div className="data-main__section-header-placeholder" />
                    <h2 className="data-main__subtitle">
                      <span>Categories</span>
                    </h2>
                    <div className="data-main__section-header-placeholder" />
                  </div>
                  {isError && <p style={{ textAlign: 'center' }}>Không tải được danh mục field.</p>}
                  {isLoading && <p style={{ textAlign: 'center' }}>Loading…</p>}
                  <div className="data-main__dataset-list">
                    {categories.map((c) => (
                      <div
                        key={c.name}
                        className="card"
                        data-testid={`data-category-${c.name}`}
                        role="button"
                        tabIndex={0}
                        style={{ cursor: 'pointer', background: 'linear-gradient(#f3dcee, #dcbdea)', color: '#222' }}
                        onClick={() => openFields({ category: c.name })}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') openFields({ category: c.name });
                        }}
                      >
                        <div className="card__content" style={{ padding: 12, minWidth: 250 }}>
                          <div style={{ fontWeight: 700, fontSize: 15 }}>{c.name}</div>
                          <div style={{ marginTop: 28, fontSize: 12 }}>
                            <b>Fields:</b> {c.fields.toLocaleString()}
                          </div>
                          <hr style={{ margin: '8px 0', opacity: 0.3 }} />
                          <div style={{ fontSize: 12 }}>Regions: {c.regions.join(', ')}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            ) : (
              <div
                className="data-main__section"
                style={{ padding: '16px 40px 40px', textAlign: 'left', background: '#fff', color: '#222', minHeight: '100vh', fontFamily: 'inherit', fontSize: 12 }}
              >
                <div style={{ margin: '12px 0', fontWeight: 700 }}>
                  <a
                    href="#"
                    style={{ color: '#2185d0' }}
                    onClick={(e) => {
                      e.preventDefault();
                      setView('home');
                    }}
                  >
                    Data
                  </a>{' '}
                  &gt; Fields
                </div>
                <div style={{ display: 'flex', gap: 32, alignItems: 'flex-end', flexWrap: 'wrap', margin: '16px 0 20px' }}>
                  <label style={{ ...LABEL_STYLE, position: 'relative' }}>
                    Search
                    <input
                      data-testid="fields-search"
                      placeholder="Name, description"
                      autoComplete="off"
                      value={fieldSearch}
                      onChange={(e) => {
                        setFieldSearch(e.target.value);
                        setPage(1);
                      }}
                      onFocus={() => setFieldFocus(true)}
                      onBlur={() => setFieldFocus(false)}
                      style={{ ...INPUT_STYLE, fontSize: 12 }}
                    />
                    {fieldFocus && (
                      <div style={{ position: 'absolute', top: '100%', left: 0, right: 0 }}>
                        <div style={{ position: 'relative' }}>
                          <SuggestionList
                            items={fieldSuggestions.filter((f) => f.name !== fieldSearch)}
                            onPick={(name) => {
                              setFieldSearch(name);
                              setPage(1);
                            }}
                          />
                        </div>
                      </div>
                    )}
                  </label>
                  <div style={LABEL_STYLE}>
                    Category
                    <span style={{ padding: '6px 0' }}>
                      <a
                        href="#"
                        data-testid="fields-category"
                        style={{ fontWeight: 700, textDecoration: 'underline', color: '#222' }}
                        onClick={(e) => {
                          e.preventDefault();
                          setCategoriesOpen(true);
                        }}
                      >
                        {category ?? 'All categories'}
                      </a>
                      {category && (
                        <button
                          aria-label="Clear category"
                          style={{ marginLeft: 8, fontFamily: 'inherit', fontSize: 12, cursor: 'pointer' }}
                          onClick={() => {
                            setCategory(null);
                            setPage(1);
                          }}
                        >
                          ✕
                        </button>
                      )}
                    </span>
                  </div>
                  <div style={{ display: 'flex', gap: 20, alignItems: 'flex-end', marginLeft: 'auto' }}>
                    <label style={LABEL_STYLE}>
                      Type
                      <select
                        data-testid="fields-type"
                        value={typeFilter}
                        onChange={(e) => {
                          setTypeFilter(e.target.value);
                          setPage(1);
                        }}
                        style={INPUT_STYLE}
                      >
                        {types.map((t) => (
                          <option key={t}>{t}</option>
                        ))}
                      </select>
                    </label>
                    <button
                      style={{
                        background: '#f26c1d',
                        color: '#fff',
                        border: 0,
                        borderRadius: 3,
                        height: 32,
                        boxSizing: 'border-box',
                        padding: '0 18px',
                        fontFamily: 'inherit', fontSize: 12,
                        fontWeight: 700,
                        cursor: 'pointer',
                      }}
                      onClick={() => {
                        setCategory(null);
                        setFieldSearch('');
                        setTypeFilter('All');
                        setPage(1);
                      }}
                    >
                      Clear
                    </button>
                  </div>
                </div>

                {isError && <p>Không tải được danh sách field.</p>}
                {isLoading && <p>Loading…</p>}
                <table data-testid="fields-table" style={{ width: '100%', borderCollapse: 'collapse', fontFamily: 'inherit', fontSize: 12 }}>
                  <thead>
                    <tr style={{ background: '#000', color: '#fff', textAlign: 'left' }}>
                      <th style={{ padding: '8px 10px', verticalAlign: 'middle' }}>Category</th>
                      <th style={{ padding: '8px 10px', verticalAlign: 'middle' }}>Field</th>
                      <th style={{ padding: '8px 10px', verticalAlign: 'middle' }}>Description</th>
                      <th style={{ padding: '8px 10px', verticalAlign: 'middle' }}>Type</th>
                      <th style={{ padding: '8px 10px', verticalAlign: 'middle' }}>Unit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((f) => (
                      <tr key={f.name} style={{ borderBottom: '1px solid #ddd', background: '#f0f0f0' }}>
                        <td style={CELL}>{f.category}</td>
                        <td style={{ ...CELL, wordBreak: 'break-all' }}>{f.name}</td>
                        <td style={{ ...CELL, maxWidth: 520 }}>{f.description ?? ''}</td>
                        <td style={CELL}>{f.type}</td>
                        <td style={CELL}>{f.unit ?? ''}</td>
                      </tr>
                    ))}
                    {!isLoading && rows.length === 0 && (
                      <tr>
                        <td colSpan={5} style={{ padding: 16, textAlign: 'center' }}>
                          Không có field nào khớp.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
                <div
                  data-testid="fields-pagination"
                  style={{
                    borderTop: '2px solid #222',
                    marginTop: 16,
                    paddingTop: 12,
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span>Page size</span>
                    <input
                      data-testid="fields-page-size"
                      type="number"
                      min={1}
                      max={500}
                      value={pageSize}
                      onChange={(e) => {
                        const n = Math.floor(Number(e.target.value));
                        if (n >= 1 && n <= 500) {
                          setPageSize(n);
                          setPage(1);
                        }
                      }}
                      style={{ ...INPUT_STYLE, width: 56, height: 26, padding: '0 6px' }}
                    />
                    <span>out of {filtered.length.toLocaleString()}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    {[
                      { label: 'Prev', target: page - 1, disabled: page <= 1 },
                      null,
                      { label: 'Next', target: page + 1, disabled: page >= pages },
                    ].map((b) =>
                      b ? (
                        <button
                          key={b.label}
                          disabled={b.disabled}
                          onClick={() => setPage(b.target)}
                          style={{
                            ...PAGER_BTN,
                            background: b.disabled ? '#d9dee3' : '#2185d0',
                            color: b.disabled ? '#8a949c' : '#fff',
                            cursor: b.disabled ? 'default' : 'pointer',
                          }}
                        >
                          {b.label}
                        </button>
                      ) : (
                        pageItems(page, pages).map((n, i) =>
                          n === 'gap' ? (
                            <span key={`g${i}`}>…</span>
                          ) : (
                            <button
                              key={n}
                              onClick={() => setPage(n)}
                              style={{
                                ...PAGER_BTN,
                                background: n === page ? '#2185d0' : '#fff',
                                color: n === page ? '#fff' : '#2185d0',
                                border: n === page ? 0 : '1px solid #cdd5db',
                                cursor: 'pointer',
                              }}
                            >
                              {n}
                            </button>
                          ),
                        )
                      ),
                    )}
                  </div>
                </div>
              </div>
            )}

            {categoriesOpen && (
              <div
                role="dialog"
                aria-label="Categories browser"
                data-testid="categories-modal"
                style={{
                  position: 'fixed',
                  inset: 0,
                  background: 'rgba(0,0,0,0.5)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  zIndex: 1000,
                }}
                onClick={() => setCategoriesOpen(false)}
              >
                <div
                  style={{ background: '#fff', color: '#222', padding: 20, minWidth: 560, borderRadius: 4, textAlign: 'left' }}
                  onClick={(e) => e.stopPropagation()}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 18, marginBottom: 12 }}>
                    <span>Categories browser</span>
                    <button aria-label="Close" onClick={() => setCategoriesOpen(false)}>
                      ✕
                    </button>
                  </div>
                  <table style={{ width: '100%', fontSize: 13, borderCollapse: 'collapse' }}>
                    <thead>
                      <tr style={{ textAlign: 'left', borderBottom: '1px solid #ccc' }}>
                        <th style={{ padding: 6 }}>Categories</th>
                        <th style={{ padding: 6 }}>Regions</th>
                        <th style={{ padding: 6 }}>Fields</th>
                      </tr>
                    </thead>
                    <tbody>
                      {categories.map((c) => (
                        <tr key={c.name} style={{ borderBottom: '1px solid #eee' }}>
                          <td style={{ padding: 6 }}>
                            <button
                              style={{ fontWeight: 700, textDecoration: 'underline' }}
                              onClick={() => openFields({ category: c.name })}
                            >
                              {c.name}
                            </button>
                          </td>
                          <td style={{ padding: 6 }}>{c.regions.join(', ')}</td>
                          <td style={{ padding: 6 }}>{c.fields.toLocaleString()}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
