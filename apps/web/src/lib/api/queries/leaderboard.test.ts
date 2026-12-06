import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import { useLeaderboard, useRankHistory } from './leaderboard';

function wrapper({ children }: { children: React.ReactNode }) {
  const client = makeQueryClient();
  return React.createElement(QueryClientProvider, { client }, children);
}

describe('useLeaderboard', () => {
  it('trả items và total thật từ API', async () => {
    const { result } = renderHook(
      () => useLeaderboard({ limit: 50, offset: 0 }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.items).toHaveLength(2);
    expect(result.current.data?.total).toBe(57);
  });
});

describe('useRankHistory', () => {
  it('không gọi API khi chưa có alpha nào được chọn', async () => {
    const { result } = renderHook(() => useRankHistory(null), { wrapper });

    expect(result.current.fetchStatus).toBe('idle');
  });

  it('lấy lịch sử hạng khi đã chọn alpha', async () => {
    const { result } = renderHook(() => useRankHistory(1), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.items).toHaveLength(3);
  });
});
