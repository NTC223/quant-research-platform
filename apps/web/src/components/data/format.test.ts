import { describe, expect, it } from 'vitest';

import { fitnessRatingIconSuffix, formatDate, formatFitnessRating, formatMetric } from './format';

describe('formatMetric', () => {
  it('hiện dấu gạch cho null và undefined -- API trả null cho metric chưa có', () => {
    expect(formatMetric(null)).toBe('—');
    expect(formatMetric(undefined)).toBe('—');
  });

  it('KHÔNG coi 0 là thiếu dữ liệu', () => {
    expect(formatMetric(0)).toBe('0.00');
  });

  it('làm tròn tỉ số về 2 chữ số thập phân', () => {
    expect(formatMetric(1.23456)).toBe('1.23');
    expect(formatMetric(-0.5)).toBe('-0.50');
  });

  it('đổi phần trăm từ tỉ lệ sang phần trăm và gắn ký hiệu', () => {
    expect(formatMetric(0.1234, 'percent')).toBe('12.34%');
    expect(formatMetric(-0.05, 'percent')).toBe('-5.00%');
    expect(formatMetric(null, 'percent')).toBe('—');
  });

  it('không vỡ với NaN hay Infinity', () => {
    expect(formatMetric(Number.NaN)).toBe('—');
    expect(formatMetric(Number.POSITIVE_INFINITY)).toBe('—');
  });

  it('đổi permyriad (margin) sang bps -- backend trả tỉ lệ thô (~0.001), toFixed(2) mặc định luôn ra "0.00"', () => {
    expect(formatMetric(0.000178, 'permyriad')).toBe('1.78 bps');
    expect(formatMetric(0.0015, 'permyriad')).toBe('15.00 bps');
    expect(formatMetric(-0.00089, 'permyriad')).toBe('-8.90 bps');
    expect(formatMetric(null, 'permyriad')).toBe('—');
  });
});

describe('formatFitnessRating', () => {
  it('gắn nhãn đúng theo ngưỡng fitness (apps/worker/app/services/metrics.py)', () => {
    expect(formatFitnessRating(2.5)).toBe('Spectacular');
    expect(formatFitnessRating(2.8)).toBe('Spectacular');
    expect(formatFitnessRating(2.0)).toBe('Excellent');
    expect(formatFitnessRating(2.49)).toBe('Excellent');
    expect(formatFitnessRating(1.5)).toBe('Good');
    expect(formatFitnessRating(1.99)).toBe('Good');
    expect(formatFitnessRating(1.0)).toBe('Average');
    expect(formatFitnessRating(1.49)).toBe('Average');
    expect(formatFitnessRating(0.99)).toBe('Needs Improvement');
    expect(formatFitnessRating(-0.5)).toBe('Needs Improvement');
  });

  it('xử lý null, undefined, NaN và ưu tiên existingRating nếu có', () => {
    expect(formatFitnessRating(null)).toBe('Needs Improvement');
    expect(formatFitnessRating(undefined)).toBe('Needs Improvement');
    expect(formatFitnessRating(Number.NaN)).toBe('Needs Improvement');
    expect(formatFitnessRating(null, 'Spectacular')).toBe('Spectacular');
  });
});

describe('fitnessRatingIconSuffix', () => {
  it('map đúng cả 5 mức rating của backend (apps/worker/app/services/metrics.py rating())', () => {
    expect(fitnessRatingIconSuffix('Spectacular')).toBe('spectacular');
    expect(fitnessRatingIconSuffix('Excellent')).toBe('excellent');
    expect(fitnessRatingIconSuffix('Good')).toBe('good');
    expect(fitnessRatingIconSuffix('Average')).toBe('average');
    expect(fitnessRatingIconSuffix('Needs Improvement')).toBe('inferior');
  });

  it('rating lạ hoặc thiếu -> mặc định "inferior", không vỡ UI', () => {
    expect(fitnessRatingIconSuffix(null)).toBe('inferior');
    expect(fitnessRatingIconSuffix(undefined)).toBe('inferior');
    expect(fitnessRatingIconSuffix('một-chuỗi-lạ')).toBe('inferior');
  });
});

describe('formatDate', () => {
  it('hiện gạch khi thiếu', () => {
    expect(formatDate(null)).toBe('—');
    expect(formatDate(undefined)).toBe('—');
  });

  it('cắt phần giờ khỏi timestamp ISO của API', () => {
    expect(formatDate('2026-09-04T13:45:00Z')).toBe('2026-09-04');
  });

  it('trả nguyên chuỗi khi không phải ngày hợp lệ, thay vì "Invalid Date"', () => {
    expect(formatDate('không-phải-ngày')).toBe('không-phải-ngày');
  });
});
