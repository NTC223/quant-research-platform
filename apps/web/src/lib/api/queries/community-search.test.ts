import { QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { searchFixture } from '@/test/msw/community.handlers';

import { useCommunitySearch } from './community-search';

function wrapper({ children }: { children: React.ReactNode }) {
  const client = makeQueryClient();
  return React.createElement(QueryClientProvider, { client }, children);
}

describe('useCommunitySearch', () => {
  it('trả dữ liệu từ /api/v1/community/search khi q khác rỗng', async () => {
    const { result } = renderHook(() => useCommunitySearch({ q: 'hello' }), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.data).toEqual(searchFixture);
  });

  it('không gọi API khi q rỗng hoặc chỉ có khoảng trắng', () => {
    const { result } = renderHook(() => useCommunitySearch({ q: '   ' }), { wrapper });

    expect(result.current.isLoading).toBe(false);
    expect(result.current.fetchStatus).toBe('idle');
  });
});
