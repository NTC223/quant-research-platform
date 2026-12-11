import { afterEach, describe, expect, it, vi } from 'vitest';

import { jitteredRetryDelay } from './retry';

describe('jitteredRetryDelay', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('chờ ngẫu nhiên trong [0, 1000·2^n)', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0.5);
    expect(jitteredRetryDelay(0)).toBe(500);
    expect(jitteredRetryDelay(1)).toBe(1000);
    vi.spyOn(Math, 'random').mockReturnValue(0);
    expect(jitteredRetryDelay(1)).toBe(0);
  });

  it('trần backoff là 10s', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0.5);
    expect(jitteredRetryDelay(10)).toBe(5000);
  });
});
