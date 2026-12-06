import { describe, expect, it } from 'vitest';

import { parseQuickFilter, serializeFilters } from './alpha-filter-model';

describe('ô lọc nhanh trên cột', () => {
  it('đọc toán tử, số trần và khoảng', () => {
    expect(parseQuickFilter('sharpe', '> 1')).toEqual({ field: 'sharpe', op: 'gt', value: 1 });
    expect(parseQuickFilter('sharpe', '>=0.5')).toEqual({ field: 'sharpe', op: 'gte', value: 0.5 });
    expect(parseQuickFilter('sharpe', '<= -2')).toEqual({ field: 'sharpe', op: 'lte', value: -2 });
    expect(parseQuickFilter('sharpe', '1.5')).toEqual({ field: 'sharpe', op: 'eq', value: 1.5 });
    expect(parseQuickFilter('sharpe', '1..3')).toEqual({ field: 'sharpe', op: 'between', value: [1, 3] });
    expect(parseQuickFilter('sharpe', '1 to 3')).toEqual({ field: 'sharpe', op: 'between', value: [1, 3] });
  });

  it('đang gõ dở hoặc sai thì chưa thành điều kiện', () => {
    expect(parseQuickFilter('sharpe', '')).toBeNull();
    expect(parseQuickFilter('sharpe', '>')).toBeNull();
    expect(parseQuickFilter('sharpe', 'abc')).toBeNull();
    expect(parseQuickFilter('date_created', '2026-1')).toBeNull();
  });

  it('text là contains, ngày đọc YYYY-MM-DD', () => {
    expect(parseQuickFilter('name', ' mom ')).toEqual({ field: 'name', op: 'contains', value: 'mom' });
    expect(parseQuickFilter('date_created', '>= 2026-11-01')).toEqual({
      field: 'date_created', op: 'gte', value: '2026-11-01',
    });
  });
});

describe('serializeFilters', () => {
  it('đổi % về tỉ lệ, bps về tỉ lệ; số khác giữ nguyên', () => {
    const json = serializeFilters([
      { field: 'returns', op: 'gt', value: 5 },
      { field: 'margin', op: 'between', value: [2, 10] },
      { field: 'sharpe', op: 'gt', value: 1 },
    ]);
    expect(JSON.parse(json!)).toEqual([
      { field: 'returns', op: 'gt', value: 0.05 },
      { field: 'margin', op: 'between', value: [0.0002, 0.001] },
      { field: 'sharpe', op: 'gt', value: 1 },
    ]);
    expect(serializeFilters([])).toBeUndefined();
  });
});
