import { describe, expect, it } from 'vitest';

import type { Tile } from '@/lib/api';
import {
  GATE_REDIRECT_WINDOW_MS,
  isPortalHost,
  findTile,
  markRedirect,
  parseRd,
  shouldAutoRedirect,
} from './gate';

function memoryStorage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() {
      return m.size;
    },
    clear: () => m.clear(),
    getItem: (k) => m.get(k) ?? null,
    key: (i) => Array.from(m.keys())[i] ?? null,
    removeItem: (k) => void m.delete(k),
    setItem: (k, v) => void m.set(k, v),
  };
}

describe('parseRd', () => {
  it('nhận URL sunstack.org hợp lệ, giữ nguyên văn', () => {
    expect(parseRd('https://airflow.sunstack.org/home?x=1')?.href).toBe(
      'https://airflow.sunstack.org/home?x=1'
    );
  });

  it('chuẩn hoá host viết hoa', () => {
    expect(parseRd('https://AIRFLOW.sunstack.org/')?.host).toBe('airflow.sunstack.org');
  });

  it.each([
    null,
    '',
    'http://airflow.sunstack.org',
    'https://evil.com',
    'https://sunstack.org',
    'https://sunstack.org.evil.com',
    'https://a.b.sunstack.org',
    'https://u:p@airflow.sunstack.org',
    'https://airflow.sunstack.org:8443',
    'https://airflow.sunstack.org./',
    'javascript:alert(1)',
    '/relative',
  ])('từ chối %s', (raw) => {
    expect(parseRd(raw)).toBeNull();
  });
});

describe('findTile / isPortalHost', () => {
  const tiles: Tile[] = [
    { service: 'airflow', title: 'Airflow', url: 'https://airflow.sunstack.org' },
    { service: 'vault', title: 'Vault', url: 'https://vault.sunstack.org' },
  ];

  it('khớp theo host', () => {
    const rd = parseRd('https://vault.sunstack.org/ui/') as URL;
    expect(findTile(tiles, rd)?.service).toBe('vault');
  });

  it('không khớp khi không có ô', () => {
    const rd = parseRd('https://trino.sunstack.org/') as URL;
    expect(findTile(tiles, rd)).toBeUndefined();
  });

  it('nhận ra host portal', () => {
    expect(isPortalHost(parseRd('https://portal.sunstack.org/iam') as URL)).toBe(true);
    expect(isPortalHost(parseRd('https://airflow.sunstack.org/') as URL)).toBe(false);
  });
});

describe('shouldAutoRedirect', () => {
  const rd = parseRd('https://airflow.sunstack.org/home') as URL;
  const other = parseRd('https://vault.sunstack.org/') as URL;
  const t = 1_000_000;

  it('lần đầu true', () => {
    expect(shouldAutoRedirect(memoryStorage(), rd, t)).toBe(true);
  });

  it('cùng rd trong cửa sổ 15s thì false, hết cửa sổ thì true', () => {
    const s = memoryStorage();
    markRedirect(s, rd, t);
    expect(shouldAutoRedirect(s, rd, t + GATE_REDIRECT_WINDOW_MS - 1)).toBe(false);
    expect(shouldAutoRedirect(s, rd, t + GATE_REDIRECT_WINDOW_MS)).toBe(true);
  });

  it('rd khác thì true', () => {
    const s = memoryStorage();
    markRedirect(s, rd, t);
    expect(shouldAutoRedirect(s, other, t + 1)).toBe(true);
  });

  it('storage ném lỗi, null hoặc JSON hỏng thì true', () => {
    const broken = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
    } as unknown as Storage;
    expect(shouldAutoRedirect(broken, rd, t)).toBe(true);
    expect(() => markRedirect(broken, rd, t)).not.toThrow();
    expect(shouldAutoRedirect(null, rd, t)).toBe(true);
    const s = memoryStorage();
    s.setItem('gate:last', '{not json');
    expect(shouldAutoRedirect(s, rd, t)).toBe(true);
  });
});
