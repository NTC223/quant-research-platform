import { describe, expect, it } from 'vitest';

import {
  addMonths,
  bucketLabel,
  customRange,
  mondayOf,
  pickBucket,
  rangeFor,
  shiftAnchor,
} from './activity-range';

describe('activity-range', () => {
  it('tuần hiện tại: Thứ Hai đến Chủ Nhật, 7 ngày, theo ngày', () => {
    expect(mondayOf('2026-11-16')).toBe('2026-11-16');
    expect(mondayOf('2026-11-22')).toBe('2026-11-16');
    expect(rangeFor('week', '2026-11-18')).toEqual({ from: '2026-11-16', to: '2026-11-22', bucket: 'day' });
  });

  it('tháng: cả tháng, chia 4 khoảng tuần; năm: 12 tháng', () => {
    expect(rangeFor('month', '2026-02-10')).toEqual({ from: '2026-02-01', to: '2026-02-28', bucket: 'week4' });
    expect(rangeFor('year', '2026-06-01')).toEqual({ from: '2026-01-01', to: '2026-12-31', bucket: 'month' });
  });

  it('khoảng bất kỳ: dưới 2 tháng -> ngày/tuần, từ 2 tháng -> tháng, quá 1 năm -> năm', () => {
    expect(pickBucket('2026-11-01', '2026-11-20')).toBe('day');
    expect(pickBucket('2026-10-01', '2026-11-04')).toBe('week');
    expect(pickBucket('2026-01-01', '2026-02-28')).toBe('month');
    expect(pickBucket('2026-01-15', '2026-03-14')).toBe('month');
    expect(pickBucket('2026-01-15', '2026-03-13')).toBe('week');
    expect(pickBucket('2026-01-01', '2026-12-31')).toBe('month');
    expect(pickBucket('2026-01-01', '2027-01-01')).toBe('year');
    expect(customRange('2025-01-01', '2026-11-16').bucket).toBe('year');
  });

  it('lùi/tiến theo tuần, tháng, năm; cộng tháng kẹp ngày cuối tháng', () => {
    expect(shiftAnchor('week', '2026-11-16', -1)).toBe('2026-11-09');
    expect(shiftAnchor('month', '2026-03-31', -1)).toBe('2026-02-01');
    expect(shiftAnchor('year', '2026-05-05', 1)).toBe('2027-01-01');
    expect(addMonths('2026-01-31', 1)).toBe('2026-02-28');
  });

  it('nhãn cột theo cách gom', () => {
    expect(bucketLabel('day', '2026-11-09', '2026-11-09')).toBe('09/11');
    expect(bucketLabel('week4', '2026-11-08', '2026-11-14')).toBe('08/11–14/11');
    expect(bucketLabel('month', '2026-03-01', '2026-03-31')).toBe('03/2026');
    expect(bucketLabel('year', '2025-01-01', '2025-12-31')).toBe('2025');
  });
});
