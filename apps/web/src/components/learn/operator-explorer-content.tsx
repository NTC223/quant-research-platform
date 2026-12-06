'use client';

import { useSearchParams } from 'next/navigation';
import { useMemo, useState } from 'react';
import { LearnSidebar } from './learn-sidebar';
import { OperatorTable } from './operator-table';
import { operatorMatches } from './learn-search';
import { OPERATOR_CATALOG, OPERATOR_CATEGORIES } from './operator-catalog';

export function OperatorExplorerContent() {
  const searchParams = useSearchParams();
  const [query, setQuery] = useState(searchParams?.get('q') ?? '');

  const filteredByCategory = useMemo(() => {
    const grouped = new Map<string, typeof OPERATOR_CATALOG>();
    for (const category of OPERATOR_CATEGORIES) {
      const entries = OPERATOR_CATALOG.filter(
        (op) => op.category === category && operatorMatches(query, op)
      );
      if (entries.length > 0) grouped.set(category, entries);
    }
    return grouped;
  }, [query]);

  const isEmpty = filteredByCategory.size === 0;

  return (
    <div className="app-learn-operators ">
      <section className="learn learn--full-width">
        <LearnSidebar activePath="/learn/operators" />
        <div className="learn__container">
          <div className="learn__switch">
            <div className="learn__content">
              <div>
                <h2 className="learn__hero-title">Operators</h2>
                <article className="panel panel--learn panel--operator-explorer">
                  <div className="panel__content">
                    <div className="operator-explorer__filters">
                      <div className="operator-explorer__search-wrapper">
                        <div className="ui left icon input data-search__search-input">
                          <input
                            name="search"
                            placeholder="Search operators"
                            type="search"
                            value={query}
                            onChange={(e) => setQuery(e.target.value)}
                          />
                          <i aria-hidden="true" className="search icon" />
                        </div>
                      </div>
                    </div>
                    <div className="operator-explorer__header">
                      Unlock more complex operators at Expert, Master and Grandmaster Genius levels.
                    </div>
                    <div className="operator-tables">
                      {isEmpty ? (
                        <p className="operator-tables__empty">
                          <span>No search results found for &apos;{query}&apos;</span>
                        </p>
                      ) : (
                        OPERATOR_CATEGORIES.filter((c) => filteredByCategory.has(c)).map((category) => (
                          <OperatorTable key={category} category={category} entries={filteredByCategory.get(category)!} />
                        ))
                      )}
                    </div>
                  </div>
                </article>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
