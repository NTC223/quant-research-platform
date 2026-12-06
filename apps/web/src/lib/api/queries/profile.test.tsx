import { QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { performanceFixture, profileFixture } from '@/test/msw/profile.handlers';

import { usePerformance, useProfile, useSaveLocation } from './profile';

function wrapper() {
  const client = makeQueryClient();
  return {
    client,
    Wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  };
}

describe('profile hooks', () => {
  it('useProfile trả hồ sơ', async () => {
    const { Wrapper } = wrapper();
    const { result } = renderHook(() => useProfile(), { wrapper: Wrapper });
    await waitFor(() => expect(result.current.data?.public_id).toBe('MP00007'));
  });

  it('usePerformance trả số liệu', async () => {
    const { Wrapper } = wrapper();
    const { result } = renderHook(() => usePerformance(), { wrapper: Wrapper });
    await waitFor(() => expect(result.current.data?.simulated.summary).toHaveLength(6));
    expect(result.current.data?.simulated.summary[5].count).toBe(performanceFixture.simulated.summary[5].count);
  });

  it('lưu một nhóm cập nhật cache hồ sơ', async () => {
    const { Wrapper, client } = wrapper();
    const profile = renderHook(() => useProfile(), { wrapper: Wrapper });
    await waitFor(() => expect(profile.result.current.data).toBeDefined());
    const save = renderHook(() => useSaveLocation(), { wrapper: Wrapper });
    await save.result.current.mutateAsync({ country: 'Japan', city: 'Tokyo' });
    await waitFor(() =>
      expect(client.getQueryData<typeof profileFixture>(['profile', 'me'])?.country).toBe('Japan'),
    );
  });
});
