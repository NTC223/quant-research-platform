import { describe, expect, it } from 'vitest';

import { formatVnDate, formatVnDateTime, vnDayEnd, vnDayStart } from './vn-time';

describe('vn-time', () => {
  it('đổi UTC sang giờ VN (+7), kể cả khi qua nửa đêm', () => {
    expect(formatVnDateTime('2026-11-16T03:02:23Z')).toBe('2026-11-16 10:02');
    expect(formatVnDateTime('2026-11-16T20:30:00Z')).toBe('2026-11-17 03:30');
    expect(formatVnDate('2026-11-16T18:00:00Z')).toBe('2026-11-17');
  });
  it('rỗng thì trả —', () => {
    expect(formatVnDate(null)).toBe('—');
    expect(formatVnDateTime(undefined)).toBe('—');
  });
  it('bộ lọc ngày là đầu/cuối ngày giờ VN', () => {
    expect(vnDayStart('2026-11-16')).toBe('2026-11-16T00:00:00+07:00');
    expect(vnDayEnd('2026-11-16')).toBe('2026-11-16T23:59:59.999+07:00');
    expect(vnDayStart('')).toBeUndefined();
  });
});
