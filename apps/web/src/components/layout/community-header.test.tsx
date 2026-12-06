import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

const nav = vi.hoisted(() => ({ pathname: '/community' }));
vi.mock('next/navigation', async (orig) => ({
  ...(await orig<typeof import('next/navigation')>()),
  usePathname: () => nav.pathname,
}));

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';

import { CommunityHeader } from './community-header';

function renderHeader() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <CommunityHeader />
    </QueryClientProvider>,
  );
}

describe('CommunityHeader', () => {
  it('hiện đủ 4 nav item, Community trỏ về /community và là mục hiện tại', () => {
    renderHeader();
    expect(screen.getByRole('link', { name: 'BRAIN platform' })).toHaveAttribute('href', '/simulate');
    const communityLink = screen.getByRole('link', { name: 'Community' });
    expect(communityLink).toHaveAttribute('href', '/community');
    expect(communityLink).toHaveAttribute('aria-current', 'page');
  });

  it('FAQ trỏ tới trang nội bộ /community/faq, Submit a request trỏ tới trang nội bộ', () => {
    renderHeader();
    expect(screen.getByRole('link', { name: 'FAQ' })).toHaveAttribute('href', '/community/faq');
    expect(screen.getByRole('link', { name: 'Submit a request' })).toHaveAttribute(
      'href',
      '/community/submit-request',
    );
  });

  it('hiện username sau khi useCurrentUser tải xong, kèm link Sign out', async () => {
    renderHeader();
    await waitFor(() => expect(screen.getByText('cong')).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Sign out' })).toHaveAttribute('href', '/oauth2/sign_out');
  });

  it('username là nút mở dropdown: My profile trỏ tới profile của mình, My activities trỏ tới /community/requests', async () => {
    renderHeader();
    const trigger = await screen.findByRole('button', { name: /cong/ });
    expect(trigger).toHaveClass('[font:inherit]');
    fireEvent.keyDown(trigger, { key: 'Enter' });

    const profile = await screen.findByRole('menuitem', { name: 'My profile' });
    expect(profile).toHaveAttribute('href', '/community/users/cong');

    const activities = screen.getByRole('menuitem', { name: 'My activities' });
    expect(activities).toHaveAttribute('href', '/community/requests');
    expect(activities).not.toHaveAttribute('aria-disabled', 'true');
    expect(activities).not.toHaveTextContent('Coming soon');
  });

  it('chưa đăng nhập: không có dropdown người dùng', async () => {
    server.use(
      http.get('*/api/v1/auth/me', () => HttpResponse.json({ detail: 'Not authenticated' }, { status: 401 })),
    );
    renderHeader();
    await waitFor(() => expect(screen.getByRole('link', { name: 'Sign out' })).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /cong/ })).toBeNull();
    expect(screen.queryByRole('menuitem', { name: 'My profile' })).toBeNull();
  });

  it('user thường không thấy link Admin', async () => {
    renderHeader();
    await waitFor(() => expect(screen.getByText('cong')).toBeInTheDocument());
    expect(screen.queryByRole('link', { name: 'Admin' })).toBeNull();
  });

  it('staff thấy link Admin trỏ về /admins', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 7, username: 'cong', role: 'moderator' }),
      ),
    );
    renderHeader();
    await waitFor(() => expect(screen.getByText('cong')).toBeInTheDocument());
    const adminLink = await screen.findByRole('link', { name: 'Admin' });
    expect(adminLink).toHaveAttribute('href', '/admins');
  });

  it('trong /admins: BRAIN platform và Community mở tab mới; ngoài /admins thì mở tab hiện tại', () => {
    nav.pathname = '/admins/staff';
    const { unmount } = renderHeader();
    for (const name of ['BRAIN platform', 'Community', 'WorldQuant BRAIN Community']) {
      const link = screen.getByRole('link', { name });
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'));
    }
    unmount();

    nav.pathname = '/community';
    renderHeader();
    expect(screen.getByRole('link', { name: 'BRAIN platform' })).not.toHaveAttribute('target');
    expect(screen.getByRole('link', { name: 'Community' })).not.toHaveAttribute('target');
    expect(screen.getByRole('link', { name: 'WorldQuant BRAIN Community' })).not.toHaveAttribute('target');
  });
});
