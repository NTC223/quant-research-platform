import { describe, expect, it } from 'vitest';

import { ApiError } from './api/errors';
import { makeQueryClient } from './query-client';

function retryOf(client: ReturnType<typeof makeQueryClient>) {
  const retry = client.getDefaultOptions().queries?.retry;
  if (typeof retry !== 'function') throw new Error('retry phải là hàm');
  return retry;
}

describe('mặc định của query client', () => {
  it('không thử lại lỗi 4xx', () => {
    const retry = retryOf(makeQueryClient());
    expect(retry(0, new ApiError(401, 'chưa đăng nhập'))).toBe(false);
    expect(retry(0, new ApiError(422, 'dữ liệu sai'))).toBe(false);
  });

  it('thử lại 5xx tối đa 2 lần', () => {
    const retry = retryOf(makeQueryClient());
    expect(retry(0, new ApiError(500, 'lỗi máy chủ'))).toBe(true);
    expect(retry(1, new ApiError(500, 'lỗi máy chủ'))).toBe(true);
    expect(retry(2, new ApiError(500, 'lỗi máy chủ'))).toBe(false);
  });
});
