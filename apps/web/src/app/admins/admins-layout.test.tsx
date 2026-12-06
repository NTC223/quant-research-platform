import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import AdminsLayout from './layout';
import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';

const mockUsePathname = vi.fn();
vi.mock('next/navigation', () => ({
  usePathname: () => mockUsePathname(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
}));

function renderLayout(children: React.ReactNode = <div>Main Content</div>) {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <AdminsLayout>{children}</AdminsLayout>
    </QueryClientProvider>,
  );
}

describe('AdminsLayout & AdminGuard', () => {
  beforeEach(() => {
    mockUsePathname.mockReturnValue('/admins');
  });

  it('moderator -> thấy Moderation, Topics, FAQ, Audit log; không thấy Staff', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 2, username: 'researcher02', role: 'moderator' }),
      ),
    );

    renderLayout();

    await waitFor(() => expect(screen.getByRole('link', { name: 'Overview' })).toBeInTheDocument());

    expect(screen.getByRole('link', { name: 'Overview' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Moderation' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'FAQ' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Audit log' })).toBeInTheDocument();

    expect(screen.getByRole('link', { name: 'Topics' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Staff' })).toBeNull();
  });

  it('lead -> thấy đủ mục menu', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
    );

    renderLayout();

    await waitFor(() => expect(screen.getByRole('link', { name: 'Overview' })).toBeInTheDocument());

    expect(screen.getByRole('link', { name: 'Overview' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Moderation' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Topics' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'FAQ' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Staff' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Audit log' })).toBeInTheDocument();
  });

  it('/admins/me 403 -> thấy "You don\'t have access to the admin area."', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ detail: 'Staff access required' }, { status: 403 }),
      ),
    );

    renderLayout();

    await waitFor(() =>
      expect(
        screen.getByRole('heading', { name: "You don't have access to the admin area." }),
      ).toBeInTheDocument(),
    );
    expect(
      screen.getByText(/This area is for community staff. If you think this is a mistake/),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to community' })).toHaveAttribute(
      'href',
      '/community',
    );
    expect(screen.queryByRole('link', { name: 'Overview' })).toBeNull();
  });
});
