import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import FaqArticlePage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <FaqArticlePage params={Promise.resolve({ articleSlug: '10-what-is-challenge-country-leaderboard' })} />
    </QueryClientProvider>,
  );
}

describe('trang /community/faq/articles/[articleSlug]', () => {
  it('vẽ tiêu đề, tác giả, số helpful thật, render markdown table thành thẻ <table>', async () => {
    renderPage();
    await waitFor(() =>
      expect(screen.getAllByText('What is Challenge-Country Leaderboard?').length).toBeGreaterThan(0),
    );
    expect(screen.getByText('NL41370')).toBeInTheDocument();
    expect(screen.getByText(/45 out of 45/)).toBeInTheDocument();
    expect(document.querySelector('table')).not.toBeNull();
  });

  it('vẽ danh sách related articles, comments tĩnh "0 comments"', async () => {
    renderPage();
    await waitFor(() =>
      expect(screen.getAllByText('What is Challenge-Country Leaderboard?').length).toBeGreaterThan(0),
    );
    expect(
      screen.getAllByText('Does my historical activity count toward my ranking?').length,
    ).toBeGreaterThan(0);
    expect(screen.getByText('0 comments')).toBeInTheDocument();
    expect(screen.getByText('Article is closed for comments.')).toBeInTheDocument();
  });
});
