import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import FaqCategoryPage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <FaqCategoryPage params={Promise.resolve({ categorySlug: '1-wq-challenge-country' })} />
    </QueryClientProvider>,
  );
}

describe('trang /community/faq/categories/[categorySlug]', () => {
  it('breadcrumb hiện tên category, vẽ danh sách article kèm link đúng {id}-{slug}', async () => {
    renderPage();
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'WQ Challenge Country' })).toBeInTheDocument(),
    );
    const link = screen
      .getByText('What is Challenge-Country Leaderboard?')
      .closest('a');
    expect(link).toHaveAttribute('href', '/community/faq/articles/10-what-is-challenge-country-leaderboard');
  });
});
