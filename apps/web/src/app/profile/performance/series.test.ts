import { describe, expect, it } from 'vitest';

import { fillDays, formatDay, formatLongDay, formatTickLabel, sumRange, toIsoDay } from './series';

describe('fillDays', () => {
  it('điền 0 cho ngày thiếu, đủ hai đầu', () => {
    const days = fillDays([{ date: '2026-10-02', count: 5 }], '2026-10-01', '2026-10-04');
    expect(days).toEqual([
      { date: '2026-10-01', count: 0 },
      { date: '2026-10-02', count: 5 },
      { date: '2026-10-03', count: 0 },
      { date: '2026-10-04', count: 0 },
    ]);
  });

  it('qua ranh giới tháng và năm nhuận', () => {
    const days = fillDays([], '2028-02-28', '2028-03-01');
    expect(days.map((d) => d.date)).toEqual(['2028-02-28', '2028-02-29', '2028-03-01']);
  });

  it('khoảng một ngày và khoảng ngược trả mảng rỗng đúng nghĩa', () => {
    expect(fillDays([], '2026-10-01', '2026-10-01')).toHaveLength(1);
    expect(fillDays([], '2026-10-02', '2026-10-01')).toEqual([]);
  });
});

describe('sumRange', () => {
  const days = [
    { date: 'a', count: 1 }, { date: 'b', count: 2 }, { date: 'c', count: 3 },
  ];
  it('cộng hai đầu đóng', () => {
    expect(sumRange(days, 0, 2)).toBe(6);
    expect(sumRange(days, 1, 1)).toBe(2);
  });
  it('chỉ số vượt biên được kẹp lại, mảng rỗng là 0', () => {
    expect(sumRange(days, -5, 99)).toBe(6);
    expect(sumRange([], 0, 0)).toBe(0);
  });
});

describe('formatDay', () => {
  it('đổi YYYY-MM-DD sang MM/DD/YYYY', () => {
    expect(formatDay('2026-10-05')).toBe('10/05/2026');
    expect(formatDay('2025-01-09')).toBe('01/09/2025');
  });
});

describe('formatLongDay', () => {
  it('viết rõ tháng bằng chữ, ngày không đệm số 0', () => {
    expect(formatLongDay('2026-09-06')).toBe('September 6, 2026');
    expect(formatLongDay('2026-10-25')).toBe('October 25, 2026');
    expect(formatLongDay('2028-02-29')).toBe('February 29, 2028');
  });
  it('không lệch ngày theo múi giờ máy (ngày đầu/cuối năm)', () => {
    expect(formatLongDay('2026-01-01')).toBe('January 1, 2026');
    expect(formatLongDay('2026-12-31')).toBe('December 31, 2026');
  });
});

describe('formatTickLabel (nhãn trục hoành)', () => {
  it('dạng "ngày. Tháng" như mẫu BRAIN, ngày không đệm số 0', () => {
    expect(formatTickLabel('2026-09-14', false)).toBe('14. Sep');
    expect(formatTickLabel('2026-01-05', false)).toBe('5. Jan');
    expect(formatTickLabel('2026-12-31', false)).toBe('31. Dec');
  });
  it('mốc đầu năm chỉ hiện năm để không nhầm hai năm liền nhau', () => {
    expect(formatTickLabel('2026-01-01', true)).toBe('2026');
  });
});

describe('toIsoDay', () => {
  it('nhận chuỗi, BusinessDay và UNIX giây', () => {
    expect(toIsoDay('2026-10-02')).toBe('2026-10-02');
    expect(toIsoDay({ year: 2026, month: 10, day: 2 })).toBe('2026-10-02');
    expect(toIsoDay({ year: 2026, month: 1, day: 5 })).toBe('2026-01-05');
    expect(toIsoDay(Date.UTC(2026, 9, 2) / 1000)).toBe('2026-10-02');
  });
  it('giá trị lạ thì null', () => {
    expect(toIsoDay(undefined)).toBeNull();
    expect(toIsoDay({})).toBeNull();
  });
});
