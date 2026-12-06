import { QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import { useAlpha, useAlphaList, useUpdateAlpha } from './alphas';

function wrapper({ children }: { children: React.ReactNode }) {
  const client = makeQueryClient();
  return React.createElement(QueryClientProvider, { client }, children);
}

describe('useAlphaList', () => {
  it('trả items và total', async () => {
    const { result } = renderHook(() => useAlphaList({ page: 1, size: 20 }), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.items).toHaveLength(1);
    expect(result.current.data?.total).toBe(1);
  });
});

describe('useAlpha', () => {
  it('không gọi API khi chưa có id', () => {
    const { result } = renderHook(() => useAlpha(null), { wrapper });
    expect(result.current.fetchStatus).toBe('idle');
  });

  it('lấy chi tiết khi có id', async () => {
    const { result } = renderHook(() => useAlpha(1), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.name).toBe('alpha thử');
  });
});

describe('mutation', () => {
  it('useUpdateAlpha gửi PATCH và trả bản đã sửa', async () => {
    const { result } = renderHook(() => useUpdateAlpha(), { wrapper });

    result.current.mutate({ id: 1, patch: { name: 'tên mới' } });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.name).toBe('tên mới');
  });
});
