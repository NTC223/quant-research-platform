import { describe, expect, it } from 'vitest';

import { isValidName, sanitizeName } from './name-rules';

describe('sanitizeName', () => {
  it('bỏ số và ký tự đặc biệt, giữ chữ có dấu và dấu cách', () => {
    expect(sanitizeName('Nguyễn Thành Công')).toBe('Nguyễn Thành Công');
    expect(sanitizeName('An2 Bình_#')).toBe('An Bình');
  });
  it('gộp nhiều dấu cách và bỏ dấu cách đầu', () => {
    expect(sanitizeName('  An   Bình')).toBe('An Bình');
  });
});

describe('isValidName', () => {
  it('chấp nhận chữ cái có dấu', () => expect(isValidName('Nguyễn Văn')).toBe(true));
  it('từ chối số, ký tự đặc biệt, rỗng', () => {
    expect(isValidName('An1')).toBe(false);
    expect(isValidName("O'Neil")).toBe(false);
    expect(isValidName('')).toBe(false);
  });
});
