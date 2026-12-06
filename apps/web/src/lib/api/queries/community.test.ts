import { QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import { useTopics, useTopicPosts, usePost, usePostComments } from './community';

function wrapper({ children }: { children: React.ReactNode }) {
  const client = makeQueryClient();
  return React.createElement(QueryClientProvider, { client }, children);
}

describe('community query hooks', () => {
  it('useTopics tải danh sách topic thật từ API', async () => {
    const { result } = renderHook(() => useTopics(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.items.map((t) => t.slug)).toEqual([
      'general-discussion', 'vietnam-users-forum',
    ]);
  });

  it('useTopicPosts tải danh sách post của 1 topic', async () => {
    const { result } = renderHook(
      () => useTopicPosts('1-general-discussion', { page: 1, size: 20 }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.items[0].title).toBe('Bài test');
  });

  it('usePost tải chi tiết 1 post', async () => {
    const { result } = renderHook(() => usePost('10-bai-test'), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.id).toBe(10);
  });

  it('usePostComments tải danh sách comment', async () => {
    const { result } = renderHook(
      () => usePostComments('10-bai-test', { page: 1, size: 20 }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.items[0].body).toContain('@cong');
  });
});
