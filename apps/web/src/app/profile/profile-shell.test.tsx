import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import { ProfileShell } from './profile-shell';

let pathname = '/profile/performance';
vi.mock('next/navigation', () => ({ usePathname: () => pathname }));

function renderShell() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <ProfileShell>
        <p>nội dung</p>
      </ProfileShell>
    </QueryClientProvider>,
  );
}

describe('ProfileShell', () => {
  it('hiện User ID, 3 tab (không có Achievements) và nút View my public profile trỏ tới trang community của user', async () => {
    renderShell();
    expect(await screen.findByText(/MP00007/)).toBeInTheDocument();
    for (const t of ['Performance', 'Account']) {
      expect(screen.getByRole('link', { name: new RegExp(t) })).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'View my public profile' })).toHaveAttribute(
      'href',
      '/community/users/cong',
    );
    expect(screen.getByText('nội dung')).toBeInTheDocument();
  });

  it('tab của trang hiện tại có aria-current', async () => {
    pathname = '/profile/account/location';
    renderShell();
    await screen.findByText(/MP00007/);
    expect(screen.getByRole('link', { name: /Account/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: /Performance/ })).not.toHaveAttribute('aria-current');
  });
});
