'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { faqSearchHref, operatorsHref, searchOperators } from './learn-search';
import { highlightMatch } from '@/app/community/faq/highlight-match';
import { useCommunitySearch } from '@/lib/api/queries/community-search';
import { useDebouncedValue } from '@/lib/use-debounced-value';
import { LearnSidebar } from './learn-sidebar';

const SUGGEST_LIMIT = 3;

export function LearnContent() {
  const [searchQuery, setSearchQuery] = useState('');
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const boxRef = useRef<HTMLDivElement>(null);
  const term = searchQuery.trim();
  const debounced = useDebouncedValue(term, 250);
  const operatorHits = searchOperators(term, SUGGEST_LIMIT);
  const faq = useCommunitySearch({ q: debounced, type: 'articles', size: SUGGEST_LIMIT });
  const faqHits = debounced === term ? (faq.data?.items ?? []).filter((i) => i.result_type === 'article').slice(0, SUGGEST_LIMIT) : [];

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, []);

  const submitSearch = () => {
    if (!term) return;
    setOpen(false);
    router.push(operatorHits.length > 0 ? operatorsHref(term) : faqSearchHref(term));
  };

  return (
    <div className="app-learn">
      <section className="learn learn--full-width">
        <LearnSidebar />
        <div className="learn__container">
          <div>
            <div className="learn__hero" style={{ overflow: 'visible', position: 'relative', zIndex: 20 }}>
              <div className="learn__hero-title">
                <span>What do you want to learn today?</span>
              </div>
              <div className="learn__hero-search-field">
                <div className="learn__input-search-container" ref={boxRef} style={{ position: 'relative' }}>
                  <div className="learn__input-search">
                    <div className="learn__input-search-content">
                      <div className="ui icon input">
                        <input
                          placeholder="Search operators, FAQ"
                          type="text"
                          value={searchQuery}
                          onChange={(e) => {
                            setSearchQuery(e.target.value);
                            setOpen(true);
                          }}
                          onFocus={() => setOpen(true)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') submitSearch();
                          }}
                          name="queryTerm"
                        />
                        <i aria-hidden="true" className="search icon" />
                      </div>
                      <div className="learn__input-search-icon" />
                    </div>
                    <div className="error" />
                  </div>
                  {open && term && (
                    <div
                      data-testid="learn-search-results"
                      style={{
                        position: 'absolute', left: 0, right: 0, top: '100%', marginTop: 4, zIndex: 30,
                        background: '#fff', color: '#333', textAlign: 'left', borderRadius: 4,
                        boxShadow: '0 8px 24px rgba(0,0,0,.25)', overflow: 'hidden',
                      }}
                    >
                      <div style={{ padding: '8px 16px 4px', fontSize: 11, fontWeight: 700, color: '#68737d', textTransform: 'uppercase' }}>
                        Operators
                      </div>
                      {operatorHits.length === 0 && (
                        <div style={{ padding: '4px 16px 8px', fontSize: 13, color: '#68737d' }}>No matching operators.</div>
                      )}
                      {operatorHits.map((op) => (
                        <Link
                          key={op.name}
                          href={operatorsHref(op.name)}
                          style={{ display: 'block', padding: '8px 16px', color: '#333' }}
                        >
                          <strong>{highlightMatch(op.name, term)}</strong>
                          <span style={{ marginLeft: 8, color: '#68737d' }}>{op.category}</span>
                          <div style={{ fontSize: 12, color: '#68737d' }}>{op.definition}</div>
                        </Link>
                      ))}
                      <div style={{ padding: '8px 16px 4px', fontSize: 11, fontWeight: 700, color: '#68737d', textTransform: 'uppercase', borderTop: '1px solid #e9ebed' }}>
                        FAQ
                      </div>
                      {faqHits.length === 0 && (
                        <div style={{ padding: '4px 16px 8px', fontSize: 13, color: '#68737d' }}>
                          {faq.isFetching ? 'Searching…' : 'No matching FAQ articles.'}
                        </div>
                      )}
                      {faqHits.map((item) => (
                        <Link
                          key={`${item.result_type}-${item.id}`}
                          href={item.href}
                          style={{ display: 'block', padding: '8px 16px', color: '#333' }}
                        >
                          <div style={{ color: '#1f73b7', fontWeight: 600 }}>{highlightMatch(item.title, term)}</div>
                          <div style={{ fontSize: 12, color: '#68737d' }}>{item.breadcrumb}</div>
                        </Link>
                      ))}
                      <Link
                        href={faqSearchHref(term)}
                        style={{ display: 'block', padding: '10px 16px', color: '#1f73b7', borderTop: '1px solid #e9ebed' }}
                      >
                        See all FAQ results for “{term}”
                      </Link>
                    </div>
                  )}
                </div>
              </div>
            </div>
            <div className="learn__content">
              <div>
                <article className="panel panel--learn">
                  <header className="panel__header">
                    <h2 className="panel__header-title panel__header-title--references">
                      Operators
                    </h2>
                    <div>
                      <Link className="learn__header-link" href="/learn/operators">
                        <span>View All</span>
                      </Link>
                    </div>
                  </header>
                  <div className="panel__content">
                    <div className="learn__box-container" data-testid="references-container">
                      <div className="learn__box-row" style={{ overflowX: 'auto' }}>
                        <Link className="learn__box-link" href="/learn/operators">
                          <h2>
                            <span>Operator list</span>
                          </h2>
                        </Link>
                      </div>
                    </div>
                  </div>
                  <footer className="panel__footer" />
                </article>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
