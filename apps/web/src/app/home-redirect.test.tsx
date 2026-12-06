import { QueryClientProvider } from '@tanstack/react-query';
import { render, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import HomePage from './page';
import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';

const replace = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace, push: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => '/',
}));

function renderHome() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <HomePage />
    </QueryClientProvider>,
  );
}

describe('HomePage (điểm vào sau đăng nhập)', () => {
  beforeEach(() => replace.mockClear());

  it.each(['lead', 'moderator'] as const)('staff %s -> /admins', async (role) => {
    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json({ user_id: 1, username: 'staff1', role })),
    );
    renderHome();
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/admins'));
    expect(replace).not.toHaveBeenCalledWith('/simulate');
  });

  it.each([401, 403, 404])('không phải staff (HTTP %i) -> /simulate', async (status) => {
    server.use(http.get('*/api/v1/admins/me', () => HttpResponse.json({ detail: 'no' }, { status })));
    renderHome();
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/simulate'));
    expect(replace).not.toHaveBeenCalledWith('/admins');
  });

  it('API lỗi tạm (502) -> vẫn vào /simulate, không kẹt trang trắng', async () => {
    server.use(http.get('*/api/v1/admins/me', () => HttpResponse.json({}, { status: 502 })));
    renderHome();
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/simulate'));
  });
});
