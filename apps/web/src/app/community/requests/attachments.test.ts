import { describe, expect, it } from 'vitest';

import { MAX_FILE_BYTES, MAX_FILES, formatFileSize, validateAttachments } from './attachments';

const f = (name: string, size = 3, type = 'image/png') =>
  new File([new Uint8Array(size)], name, { type });

describe('validateAttachments', () => {
  it('hợp lệ -> null', () => {
    expect(validateAttachments([], [f('a.png'), f('b.PDF'), f('c.xlsx')])).toBeNull();
  });

  it('tổng số file (đã chọn + mới) vượt 5', () => {
    expect(MAX_FILES).toBe(5);
    expect(validateAttachments([f('1.png'), f('2.png'), f('3.png')], [f('4.png'), f('5.png'), f('6.png')]))
      .toBe('You can attach up to 5 files');
    expect(validateAttachments([], [1, 2, 3, 4, 5].map((i) => f(`${i}.png`)))).toBeNull();
  });

  it('quá 10 MB, đúng 10 MB thì được', () => {
    expect(validateAttachments([], [f('big.png', MAX_FILE_BYTES + 1)])).toBe('big.png is larger than 10 MB');
    expect(validateAttachments([], [f('ok.png', MAX_FILE_BYTES)])).toBeNull();
  });

  it('đuôi không cho phép (kể cả giấu đuôi) và không đuôi', () => {
    expect(validateAttachments([], [f('a.html')])).toBe('a.html: file type not allowed');
    expect(validateAttachments([], [f('evil.png.exe')])).toBe('evil.png.exe: file type not allowed');
    expect(validateAttachments([], [f('noext')])).toBe('noext: file type not allowed');
  });

  it('file rỗng', () => {
    expect(validateAttachments([], [f('e.png', 0)])).toBe('e.png is empty');
  });
});

describe('formatFileSize', () => {
  it('B / KB / MB', () => {
    expect(formatFileSize(512)).toBe('512 B');
    expect(formatFileSize(100 * 1024)).toBe('100 KB');
    expect(formatFileSize(Math.round(1.5 * 1024 * 1024))).toBe('1.5 MB');
  });
});
