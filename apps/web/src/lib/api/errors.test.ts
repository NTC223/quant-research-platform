import { describe, expect, it } from 'vitest';
import { ApiError, codeFrom, detailFrom } from './errors';

describe('errors: detailFrom, codeFrom, ApiError', () => {
  it('detailFrom với detail là object có message trả message', () => {
    const body = {
      detail: {
        error: 'self_correlation_stale',
        message: 'Re-check self-correlation',
      },
    };
    expect(detailFrom(body, 409)).toBe('Re-check self-correlation');
  });

  it('codeFrom trả detail.error khi là string, undefined khi không có hoặc không phải string', () => {
    const body = {
      detail: {
        error: 'self_correlation_stale',
        message: 'Re-check self-correlation',
      },
    };
    expect(codeFrom(body)).toBe('self_correlation_stale');
    expect(codeFrom({ detail: 'x' })).toBeUndefined();
    expect(codeFrom({ detail: { other: 123 } })).toBeUndefined();
    expect(codeFrom(null)).toBeUndefined();
    expect(codeFrom('plain text')).toBeUndefined();
  });

  it('detailFrom giữ nguyên hành vi với detail string, mảng 422, hoặc fallback', () => {
    expect(detailFrom({ detail: 'Plain detail message' }, 400)).toBe('Plain detail message');
    expect(
      detailFrom({ detail: [{ loc: ['body', 'field'], msg: 'field required', type: 'value_error' }] }, 422),
    ).toBe('field required');
    expect(detailFrom('Raw error text', 500)).toBe('HTTP 500: Raw error text');
    expect(detailFrom(null, 409)).toBe('Yêu cầu thất bại (HTTP 409)');
  });

  it('ApiError lưu code trong thuộc tính code', () => {
    const err = new ApiError(409, 'Detail msg', 'self_correlation_stale');
    expect(err.status).toBe(409);
    expect(err.detail).toBe('Detail msg');
    expect(err.code).toBe('self_correlation_stale');
    expect(err.message).toBe('Detail msg');
  });
});
