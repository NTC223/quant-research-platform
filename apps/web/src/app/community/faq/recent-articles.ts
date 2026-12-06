import { useSyncExternalStore } from 'react';

const STORAGE_KEY = 'faq.recentArticles';
const CHANGE_EVENT = 'faq:recent-articles-change';
const MAX_RECENT = 6;

export interface RecentArticle {
  id: number;
  slug: string;
  title: string;
}

function readRaw(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function parse(raw: string | null): RecentArticle[] {
  if (!raw) return [];
  try {
    return JSON.parse(raw) as RecentArticle[];
  } catch {
    return [];
  }
}

export function recordRecentArticle(article: RecentArticle) {
  try {
    const next = [article, ...parse(readRaw()).filter((a) => a.id !== article.id)].slice(0, MAX_RECENT);
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    window.dispatchEvent(new Event(CHANGE_EVENT));
  } catch {
  }
}

function subscribe(onChange: () => void) {
  window.addEventListener('storage', onChange);
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => {
    window.removeEventListener('storage', onChange);
    window.removeEventListener(CHANGE_EVENT, onChange);
  };
}

export function useRecentArticles(): RecentArticle[] {
  const raw = useSyncExternalStore(subscribe, readRaw, () => null);
  return parse(raw);
}
