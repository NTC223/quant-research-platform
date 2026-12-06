import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { userMeFixture } from '@/test/msw/auth.handlers';

import { Navbar } from './navbar';

vi.mock('next/navigation', () => ({ usePathname: () => '/simulate' }));

function renderNavbar() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <Navbar />
    </QueryClientProvider>,
  );
}

describe('Navbar user menu', () => {
  it('chỉ hiện username, không hiện email', async () => {
    renderNavbar();
    expect((await screen.findAllByText(userMeFixture.username)).length).toBeGreaterThan(0);
    expect(screen.queryByText(userMeFixture.email)).not.toBeInTheDocument();
  });

  it('link Performance và Account trỏ tới trang profile', async () => {
    renderNavbar();
    await screen.findAllByText(userMeFixture.username);
    expect(screen.getByRole('link', { name: 'Performance' })).toHaveAttribute('href', '/profile/performance');
    expect(screen.getByRole('link', { name: 'Account' })).toHaveAttribute(
      'href',
      '/profile/account/basic-details',
    );
  });

  it('bấm Language mở popup chọn ngôn ngữ chỉ có English, Save đóng lại', async () => {
    renderNavbar();
    await screen.findAllByText(userMeFixture.username);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Language' }));
    expect(screen.getByRole('dialog', { name: 'Language' })).toBeInTheDocument();
    expect(screen.getAllByRole('radio')).toHaveLength(1);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('Navbar mục Challenge', () => {
  it('không còn Competitions, Team, IQC, Consultant program', async () => {
    renderNavbar();
    expect(screen.queryByText(/Competitions/)).not.toBeInTheDocument();
    expect(screen.queryByText('Team')).not.toBeInTheDocument();
    expect(screen.queryByText(/IQC/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Consultant program/)).not.toBeInTheDocument();
  });

  it('bấm Challenge mở menu hiện Score hiện tại, link tới /challenge', async () => {
    renderNavbar();
    const dropdown = screen.getByTestId('nav-challenge-desktop').querySelector('[role="listbox"]') as HTMLElement;
    expect(dropdown.className).toContain('header__img--competitions');
    expect(dropdown).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(dropdown);
    expect(dropdown).toHaveAttribute('aria-expanded', 'true');
    const scores = await screen.findAllByTestId('nav-challenge-score');
    expect(scores[0]).toHaveTextContent(/Score:\s*12[,.]?500/);
    expect(scores[0].closest('a')).toHaveAttribute('href', '/challenge');
  });
});

describe('Navbar liên kết nội bộ', () => {
  it('FAQ và Support của dấu ? trỏ tới trang nội bộ, không còn link WorldQuant ngoài', () => {
    renderNavbar();
    expect(screen.getByRole('link', { name: 'FAQ' })).toHaveAttribute('href', '/community/faq');
    expect(screen.getByRole('link', { name: 'Support' })).toHaveAttribute('href', '/community/submit-request');
    expect(document.querySelector('a[href*="support.worldquantbrain.com"]')).toBeNull();
  });

  it('không còn Refer a friend, Achievements và Agreements (Agreements vẫn là tab ở trang profile)', () => {
    renderNavbar();
    expect(screen.queryByText('Refer a friend')).not.toBeInTheDocument();
    expect(screen.queryByText('Achievements')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Agreements' })).not.toBeInTheDocument();
  });
});
