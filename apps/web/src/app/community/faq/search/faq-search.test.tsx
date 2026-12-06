import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import { http, HttpResponse } from 'msw';

import SearchPage from './page';

vi.mock('next/navigation', async () => {
  const actual = await vi.importActual('next/navigation');
  return {
    ...actual,
    useSearchParams: () => new URLSearchParams('q=hello'),
    useRouter: () => ({ push: vi.fn() }),
  };
});

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <SearchPage />
    </QueryClientProvider>,
  );
}

describe('trang /community/faq/search', () => {
  it('vẽ tiêu đề số kết quả + type counts + danh sách kết quả', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText(/results for/)).toBeInTheDocument());
    expect(screen.getByText(/2 results for "hello"/)).toBeInTheDocument();
    expect(screen.getByText('All types (2)')).toBeInTheDocument();
    expect(screen.getByText('Articles (1)')).toBeInTheDocument();
    expect(screen.getByText('Community (1)')).toBeInTheDocument();
    expect(screen.getByText((_, el) => el?.textContent === "Hello, I'm stuck")).toBeInTheDocument();
  });

  it('không vẽ sidebar By Topic khi type khác community', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText(/results for/)).toBeInTheDocument());
    expect(screen.queryByText(/By Topic/)).not.toBeInTheDocument();
  });

  it('vẽ sidebar By Topic khi bấm filter Community', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText(/results for/)).toBeInTheDocument());
    fireEvent.click(screen.getByText('Community (1)'));
    await waitFor(() => expect(screen.getByText(/By Topic/)).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /General Discussion/ })).toBeInTheDocument();
  });

  it('vẽ empty state khi 0 kết quả', async () => {
    server.use(
      http.get('*/api/v1/community/search', () =>
        HttpResponse.json({
          query: 'zzznope', type_counts: { all: 0, articles: 0, community: 0 },
          topic_counts: [], items: [], total: 0, page: 1, size: 20, pages: 1,
        }),
      ),
    );
    renderPage();
    await waitFor(() => expect(screen.getByText(/No results/)).toBeInTheDocument());
  });
});
