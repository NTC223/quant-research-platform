import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import CommunityPage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <CommunityPage />
    </QueryClientProvider>,
  );
}

describe('trang /community', () => {
  it('vẽ danh sách topic thật từ API', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('General Discussion')).toBeInTheDocument());
    expect(screen.getByText('Vietnam Users Forum')).toBeInTheDocument();
  });

  it('link topic trỏ tới đúng URL {id}-{slug}', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('General Discussion')).toBeInTheDocument());
    const link = screen.getByText('General Discussion').closest('a');
    expect(link).toHaveAttribute('href', '/community/topics/1-general-discussion');
  });

  it('nút New post trỏ tới /community/posts/new', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('General Discussion')).toBeInTheDocument());
    const links = screen.getAllByRole('link', { name: 'New post' });
    expect(links.length).toBeGreaterThan(0);
    for (const link of links) expect(link).toHaveAttribute('href', '/community/posts/new');
  });

  it('gõ vào ô tìm kiếm chỉ còn topic khớp tên', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('General Discussion')).toBeInTheDocument());
    fireEvent.change(screen.getByPlaceholderText('Search'), { target: { value: 'vietnam' } });
    expect(screen.queryByText('General Discussion')).not.toBeInTheDocument();
    expect(screen.getByText('Vietnam Users Forum')).toBeInTheDocument();
  });

  it('tìm kiếm không khớp gì hiện thông báo, không phải lưới rỗng im lặng', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('General Discussion')).toBeInTheDocument());
    fireEvent.change(screen.getByPlaceholderText('Search'), { target: { value: 'zzz-no-match' } });
    expect(screen.getByText('No topics match your search.')).toBeInTheDocument();
  });
});
