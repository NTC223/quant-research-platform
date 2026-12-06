import { OPERATOR_CATALOG, type OperatorCatalogEntry } from './operator-catalog';

export function operatorMatches(query: string, entry: Pick<OperatorCatalogEntry, 'name' | 'definition' | 'description'>): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return (
    entry.name.toLowerCase().includes(q) ||
    entry.definition.toLowerCase().includes(q) ||
    entry.description.toLowerCase().includes(q)
  );
}

export function searchOperators(query: string, limit = 8): OperatorCatalogEntry[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const rank = (e: OperatorCatalogEntry) =>
    e.name.toLowerCase().startsWith(q) ? 0 : e.name.toLowerCase().includes(q) ? 1 : 2;
  return OPERATOR_CATALOG.filter((e) => operatorMatches(q, e))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
    .slice(0, limit);
}

export const operatorsHref = (q: string) => `/learn/operators?q=${encodeURIComponent(q)}`;
export const faqSearchHref = (q: string) => `/community/faq/search?q=${encodeURIComponent(q)}`;
