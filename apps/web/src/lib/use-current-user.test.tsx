import { QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { userMeFixture } from '@/test/msw/auth.handlers';
import { server } from '@/test/msw/server';

import { useCurrentUser } from './use-current-user';

function wrapper({ children }: { children: React.ReactNode }) {
  const client = makeQueryClient();
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe('useCurrentUser', () => {
  it('thu hẹp user từ /api/v1/auth/me xuống đúng 4 trường của hợp đồng', async () => {
    const { result } = renderHook(() => useCurrentUser(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.user).toEqual({
      id: 7,
      username: 'cong',
      email: 'cong@example.com',
      roles: ['researcher'],
    });
  });

  it('trả user null khi chưa đăng nhập (401)', async () => {
    server.use(
      http.get('*/api/v1/auth/me', () =>
        HttpResponse.json({ detail: 'Not authenticated' }, { status: 401 }),
      ),
    );

    const { result } = renderHook(() => useCurrentUser(), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.user).toBeNull();
  });

  it('truyền thẳng isLoading để trang biết chưa nên gọi API', () => {
    const { result } = renderHook(() => useCurrentUser(), { wrapper });

    expect(result.current.isLoading).toBe(true);
    expect(result.current.user).toBeNull();
  });
});

