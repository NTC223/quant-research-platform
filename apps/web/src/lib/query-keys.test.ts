import { describe, expect, it } from 'vitest';

import { queryKeys } from './query-keys';

describe('queryKeys', () => {
  it('khoá danh sách mang tham số nên đổi bộ lọc là đổi cache', () => {
    const a = queryKeys.alphas.list({ page: 1, status: 'draft' });
    const b = queryKeys.alphas.list({ page: 2, status: 'draft' });

    expect(a).not.toEqual(b);
  });

  it('mọi khoá alphas dùng chung tiền tố để invalidate một phát là sạch', () => {
    const root = queryKeys.alphas.all();

    expect(queryKeys.alphas.list({ page: 1 }).slice(0, root.length)).toEqual([...root]);
    expect(queryKeys.alphas.detail(9).slice(0, root.length)).toEqual([...root]);
  });

  it('mọi miền đều có tiền tố riêng -- kể cả miền mà chặng sau thêm vào', () => {
    const roots = Object.values(queryKeys).map((domain) =>
      typeof domain === 'function' ? domain()[0] : domain.all()[0],
    );

    expect(roots.length).toBeGreaterThanOrEqual(6);
    expect(new Set(roots).size).toBe(roots.length);
  });

  it('khoá lặp lại là bằng nhau theo giá trị, để TanStack Query trúng cache', () => {
    expect(queryKeys.alphas.detail(3)).toEqual(queryKeys.alphas.detail(3));
  });
});
