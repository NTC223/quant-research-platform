import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import TopicPostsPage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <TopicPostsPage params={Promise.resolve({ topicSlug: '1-general-discussion' })} />
    </QueryClientProvider>,
  );
}

describe('trang /community/topics/[topicSlug]', () => {
  it('vẽ danh sách post thật từ API', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    expect(screen.getByText(/cong/)).toBeInTheDocument();
  });

  it('link post trỏ tới đúng URL {id}-{slug}', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    const link = screen.getByText('Bài test').closest('a');
    expect(link).toHaveAttribute('href', '/community/posts/10-bai-test');
  });

  it('nút New post trỏ tới /community/posts/new kèm topic được chọn sẵn, không còn form ẩn/hiện', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    const link = screen.getByRole('link', { name: 'New post' });
    expect(link).toHaveAttribute('href', '/community/posts/new?topic=general-discussion');
    expect(screen.queryByPlaceholderText('Title')).toBeNull();
  });
});
