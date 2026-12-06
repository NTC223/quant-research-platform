import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';

import { api, unwrap } from './client';
import { ApiError } from './errors';

describe('client openapi-fetch', () => {
  it('trả Alpha.id là number, không phải string', async () => {
    const result = await api.GET('/api/v1/alphas/');
    const data = await unwrap(result);

    expect(data.items).toHaveLength(1);
    expect(typeof data.items[0].id).toBe('number');
    expect(data.items[0].id).toBe(1);
  });

  it('ném ApiError giữ nguyên status và detail khi API trả lỗi', async () => {
    server.use(
      http.get('*/api/v1/alphas/', () =>
        HttpResponse.json({ detail: 'Không có quyền' }, { status: 403 }),
      ),
    );

    const result = await api.GET('/api/v1/alphas/');

    await expect(unwrap(result)).rejects.toThrow(ApiError);
    await expect(unwrap(result)).rejects.toMatchObject({
      status: 403,
      detail: 'Không có quyền',
    });
  });
});
