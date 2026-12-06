import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';

import { CommunityHeader } from './community-header';

vi.mock('next/navigation', () => ({
  usePathname: () => '/admins/moderation',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
}));

function renderHeader(role: 'lead' | 'moderator') {
  server.use(
    http.get('*/api/v1/admins/me', () => HttpResponse.json({ user_id: 7, username: 'cong', role })),
  );
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <CommunityHeader />
    </QueryClientProvider>,
  );
}

describe('CommunityHeader trong /admins', () => {
  it('ẩn FAQ và Submit a request, thay chữ Admin bằng vai trò', async () => {
    renderHeader('lead');
    await waitFor(() => expect(screen.getByText('Team lead')).toBeInTheDocument());
    expect(screen.queryByRole('link', { name: 'Admin' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'FAQ' })).toBeNull();
    expect(screen.queryByText('Submit a request')).toBeNull();
  });

  it('moderator thấy nhãn Moderator', async () => {
    renderHeader('moderator');
    await waitFor(() => expect(screen.getByText('Moderator')).toBeInTheDocument());
  });
});
