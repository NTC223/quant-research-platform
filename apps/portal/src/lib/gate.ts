import type { Tile } from '@/lib/api';

export const GATE_STORAGE_KEY = 'gate:last';
export const GATE_REDIRECT_WINDOW_MS = 15_000;

const PORTAL_HOST = 'portal.sunstack.org';
const RD_HOST = /^[a-z0-9-]+\.sunstack\.org$/;

export function parseRd(raw: string | null): URL | null {
  if (!raw) return null;
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return null;
  }
  if (url.protocol !== 'https:') return null;
  if (url.username || url.password || url.port) return null;
  if (!RD_HOST.test(url.host)) return null;
  return url;
}

export function findTile(tiles: Tile[], rd: URL): Tile | undefined {
  return tiles.find((t) => {
    try {
      return new URL(t.url).host === rd.host;
    } catch {
      return false;
    }
  });
}

export function isPortalHost(rd: URL): boolean {
  return rd.host === PORTAL_HOST;
}

export function shouldAutoRedirect(storage: Storage | null, rd: URL, now: number): boolean {
  if (!storage) return true;
  try {
    const raw = storage.getItem(GATE_STORAGE_KEY);
    if (!raw) return true;
    const last = JSON.parse(raw) as { rd?: unknown; at?: unknown };
    if (last.rd !== rd.href || typeof last.at !== 'number') return true;
    return now - last.at >= GATE_REDIRECT_WINDOW_MS;
  } catch {
    return true;
  }
}

export function markRedirect(storage: Storage | null, rd: URL, now: number): void {
  if (!storage) return;
  try {
    storage.setItem(GATE_STORAGE_KEY, JSON.stringify({ rd: rd.href, at: now }));
  } catch {
  }
}
