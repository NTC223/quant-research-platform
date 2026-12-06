import { describe, expect, it } from 'vitest';

import { shortDisplayName } from './display-name';

describe('shortDisplayName', () => {
  it('có username ngắn thì giữ nguyên', () => {
    expect(shortDisplayName({ username: 'cong', email: 'cong@x.com' })).toBe('cong');
  });
  it('username dài thì cắt 12 ký tự đầu', () => {
    expect(shortDisplayName({ username: 'researcher0123456', email: 'a@b.c' })).toBe('researcher01');
  });
  it('không có username thì lấy 7 ký tự đầu của email', () => {
    expect(shortDisplayName({ username: '', email: 'minhanhjp38@gmail.com' })).toBe('minhanh');
  });
  it('username thực chất là email thì cũng lấy 7 ký tự đầu của email', () => {
    expect(shortDisplayName({ username: 'minhanhjp38@gmail.com', email: 'minhanhjp38@gmail.com' })).toBe('minhanh');
  });
  it('không có gì thì trả chuỗi rỗng', () => {
    expect(shortDisplayName({})).toBe('');
  });
});
