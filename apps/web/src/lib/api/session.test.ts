import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest';

import { server } from '@/test/msw/server';

import { api } from './client';
import { ApiError } from './errors';
import { phien } from './session';

describe('phiên đăng nhập hết hạn', () => {
  let chuyenHuong: MockInstance<(url: string) => void>;

  beforeEach(() => {
    phien.daChuyenHuong = false;
    chuyenHuong = vi.spyOn(phien, 'chuyenHuong').mockImplementation(() => {});
  });

  afterEach(() => {
    chuyenHuong.mockRestore();
  });

  it('fetch lỗi + /oauth2/auth trả 401 -> ApiError 401 và chuyển về trang đăng nhập', async () => {
    window.history.pushState({}, '', '/simulate?tab=2');
    server.use(
      http.get('*/api/v1/alphas/', () => HttpResponse.error()),
      http.get('*/oauth2/auth', () => new HttpResponse(null, { status: 401 })),
    );

    const loi = await api.GET('/api/v1/alphas/').catch((e: unknown) => e);

    expect(loi).toBeInstanceOf(ApiError);
    expect(loi).toMatchObject({ status: 401 });
    expect((loi as ApiError).detail).toMatch(/Phiên đăng nhập đã hết hạn/);
    expect(chuyenHuong).toHaveBeenCalledTimes(1);
    expect(chuyenHuong).toHaveBeenCalledWith(
      `/oauth2/start?rd=${encodeURIComponent('/simulate?tab=2')}`,
    );
  });

  it('nhiều request cùng hỏng chỉ chuyển hướng một lần', async () => {
    server.use(
      http.get('*/api/v1/alphas/', () => HttpResponse.error()),
      http.get('*/oauth2/auth', () => new HttpResponse(null, { status: 401 })),
    );

    await Promise.allSettled([api.GET('/api/v1/alphas/'), api.GET('/api/v1/alphas/')]);

    expect(chuyenHuong).toHaveBeenCalledTimes(1);
  });

  it('fetch lỗi nhưng phiên còn sống (202) -> giữ nguyên lỗi mạng, không chuyển hướng', async () => {
    server.use(
      http.get('*/api/v1/alphas/', () => HttpResponse.error()),
      http.get('*/oauth2/auth', () => new HttpResponse(null, { status: 202 })),
    );

    const loi = await api.GET('/api/v1/alphas/').catch((e: unknown) => e);

    expect(loi).toBeInstanceOf(TypeError);
    expect(chuyenHuong).not.toHaveBeenCalled();
  });

  it('mất mạng thật (cả /oauth2/auth cũng hỏng) -> giữ nguyên lỗi mạng, không chuyển hướng', async () => {
    server.use(
      http.get('*/api/v1/alphas/', () => HttpResponse.error()),
      http.get('*/oauth2/auth', () => HttpResponse.error()),
    );

    const loi = await api.GET('/api/v1/alphas/').catch((e: unknown) => e);

    expect(loi).toBeInstanceOf(TypeError);
    expect(chuyenHuong).not.toHaveBeenCalled();
  });

  it('môi trường không có oauth2-proxy (404) -> giữ nguyên lỗi mạng, không chuyển hướng', async () => {
    server.use(
      http.get('*/api/v1/alphas/', () => HttpResponse.error()),
      http.get('*/oauth2/auth', () => new HttpResponse(null, { status: 404 })),
    );

    const loi = await api.GET('/api/v1/alphas/').catch((e: unknown) => e);

    expect(loi).toBeInstanceOf(TypeError);
    expect(chuyenHuong).not.toHaveBeenCalled();
  });
});
