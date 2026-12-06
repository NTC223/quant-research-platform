import { describe, expect, it } from 'vitest';

import { isCompleteVnPhone, phoneGhost, sanitizeVnPhone, toE164Vn } from './phone-vn';

describe('số điện thoại VN', () => {
  it('chỉ giữ chữ số; dạng trong nước phải bắt đầu bằng 0 và tối đa 10 số', () => {
    expect(sanitizeVnPhone('0912 345-678abc')).toBe('0912345678');
    expect(sanitizeVnPhone('09123456789999')).toBe('0912345678');
    expect(sanitizeVnPhone('912345678')).toBe('');
    expect(sanitizeVnPhone('abc')).toBe('');
  });

  it('dạng +84: đúng tiền tố, tối đa 9 số sau +84', () => {
    expect(sanitizeVnPhone('+84 942 364 996')).toBe('+84942364996');
    expect(sanitizeVnPhone('+849423649961234')).toBe('+84942364996');
    expect(sanitizeVnPhone('+')).toBe('+');
    expect(sanitizeVnPhone('+8')).toBe('+8');
    expect(sanitizeVnPhone('+1234')).toBe('+');
    expect(sanitizeVnPhone('+85')).toBe('+8');
  });

  it('gợi ý mờ là phần còn thiếu', () => {
    expect(phoneGhost('+84')).toBe('xxxxxxxxx');
    expect(phoneGhost('+84942')).toBe('xxxxxx');
    expect(phoneGhost('+84942364996')).toBe('');
    expect(phoneGhost('09')).toBe('xxxxxxxx');
    expect(phoneGhost('')).toBe('');
  });

  it('hợp lệ khi đủ độ dài; đổi 0 đầu thành +84 khi gửi API', () => {
    expect(isCompleteVnPhone('0912345678')).toBe(true);
    expect(isCompleteVnPhone('+84912345678')).toBe(true);
    expect(isCompleteVnPhone('091234567')).toBe(false);
    expect(isCompleteVnPhone('+8491234567')).toBe(false);
    expect(toE164Vn('0912345678')).toBe('+84912345678');
    expect(toE164Vn('+84912345678')).toBe('+84912345678');
  });
});
