import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import { challengeMeEmptyFixture } from '@/test/msw/challenge.handlers';

const mockUseCurrentUser = vi.fn();
vi.mock('@/lib/use-current-user', () => ({
  useCurrentUser: () => mockUseCurrentUser(),
}));

import ChallengePage from './page';

function renderPage(client = makeQueryClient()) {
  return render(
    <QueryClientProvider client={client}>
      <ChallengePage />
    </QueryClientProvider>,
  );
}

describe('trang /challenge', () => {
  it('khối tiêu đề hiện Level (chấm + nhãn) và Score của mình từ /me', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => {
      expect(screen.getByText(/12[,.]?500/)).toBeInTheDocument();
    });
    expect(screen.getByText('Gold')).toBeInTheDocument();
    expect(screen.getByText('Leaderboard')).toBeInTheDocument();
  });

  it('hạng chưa cao nhất: hiện % tiến độ và Next Level theo ngưỡng API; cột Alphas hiện số alpha đã submit', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    server.use(
      http.get('*/api/v1/challenge/me', () =>
        HttpResponse.json({
          ...challengeMeEmptyFixture,
          total: 1639,
          level: 'bronze',
          next_level: 'silver',
          next_level_threshold: 5000,
        }),
      ),
    );
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('33%')).toBeInTheDocument();
    });
    const nextBox = screen.getByText('Next Level').parentElement as HTMLElement;
    expect(within(nextBox).getByText(/5[,.]?000/)).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Alphas' })).toBeInTheDocument();
    await waitFor(() => {
      const row = screen.getByText('alice').closest('tr') as HTMLElement;
      expect(within(row).getByText('3')).toBeInTheDocument();
    });
  });

  it('đã ở hạng cao nhất thì không hiện thanh tiến độ và Next Level', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();
    await waitFor(() => {
      expect(screen.getByText(/12[,.]?500/)).toBeInTheDocument();
    });
    expect(screen.queryByText('Next Level')).not.toBeInTheDocument();
  });

  it('hiển thị bảng điểm theo ngày', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('2026-10-16')).toBeInTheDocument();
    });
    expect(screen.getByText('2026-10-15')).toBeInTheDocument();
    expect(screen.getByText(/1[,.]?657/)).toBeInTheDocument();
    expect(screen.getByText(/2[,.]?000/)).toBeInTheDocument();
  });

  it('bảng xếp hạng có cột Rank/User/Level/Score và hai dòng cùng hạng 1', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('alice')).toBeInTheDocument();
    });
    expect(screen.getByText('bob')).toBeInTheDocument();
    expect(screen.getByText('charlie')).toBeInTheDocument();
    for (const h of ['Rank', 'User', 'Level', 'Score']) {
      expect(screen.getByRole('columnheader', { name: h })).toBeInTheDocument();
    }

    const aliceRow = screen.getByText('alice').closest('tr') as HTMLElement;
    const bobRow = screen.getByText('bob').closest('tr') as HTMLElement;
    expect(within(aliceRow).getByText('1')).toBeInTheDocument();
    expect(within(bobRow).getByText('1')).toBeInTheDocument();
  });

  it('hiển thị trạng thái rỗng khi chưa có điểm', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    server.use(
      http.get('*/api/v1/challenge/me', () => HttpResponse.json(challengeMeEmptyFixture)),
    );
    renderPage();

    await waitFor(() => {
      expect(
        screen.getByText('No Challenge points yet. Submit an alpha to get started.'),
      ).toBeInTheDocument();
    });
  });

  it('đánh dấu (Me) cho dòng của người dùng đang đăng nhập và có dòng "Me" ghim trên cùng', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 1, username: 'alice', email: 'a@b.c', roles: ['researcher'] },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('alice (Me)')).toBeInTheDocument();
    });
    expect(screen.getAllByText('alice').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('(Me)')).toBeInTheDocument();
  });

  it('khi tải /me lỗi thì Level và Score hiện "—"', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    server.use(
      http.get('*/api/v1/challenge/me', () =>
        HttpResponse.json({ detail: 'Internal Server Error' }, { status: 500 }),
      ),
    );
    const client = makeQueryClient();
    client.setDefaultOptions({ queries: { retry: false } });
    renderPage(client);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toBeInTheDocument();
    });
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
  });

  it('xử lý an toàn khi ledger có cả dòng p3-v1 lẫn dòng p3-v2 (alpha_id null)', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => {
      expect(screen.getByText(/12[,.]?500/)).toBeInTheDocument();
    });
    expect(screen.getByText('2026-10-16')).toBeInTheDocument();
  });
});
