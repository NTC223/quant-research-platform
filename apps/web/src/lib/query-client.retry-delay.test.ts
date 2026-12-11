import { afterEach, describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from './query-client';

function retryDelayOf(client: ReturnType<typeof makeQueryClient>) {
  const delay = client.getDefaultOptions().queries?.retryDelay;
  if (typeof delay !== 'function') throw new Error('retryDelay phải là hàm');
  return (n: number) => delay(n, new Error('x'));
}

describe('retryDelay có jitter', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('chờ ngẫu nhiên trong [0, 1000·2^n)', () => {
    const delay = retryDelayOf(makeQueryClient());
    vi.spyOn(Math, 'random').mockReturnValue(0.5);
    expect(delay(0)).toBe(500);
    expect(delay(1)).toBe(1000);
    vi.spyOn(Math, 'random').mockReturnValue(0);
    expect(delay(1)).toBe(0);
  });

  it('trần backoff là 10s', () => {
    const delay = retryDelayOf(makeQueryClient());
    vi.spyOn(Math, 'random').mockReturnValue(0.5);
    expect(delay(10)).toBe(5000);
  });
});
