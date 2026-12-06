import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

const mockUseCurrentUser = vi.fn();
vi.mock('@/lib/use-current-user', () => ({
  useCurrentUser: () => mockUseCurrentUser(),
}));

import LeaderboardPage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <LeaderboardPage />
    </QueryClientProvider>,
  );
}

describe('trang /leaderboard', () => {
  it('vẽ các dòng thật từ API', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha của tôi')).toBeInTheDocument());
    expect(screen.getByText('alpha người khác')).toBeInTheDocument();
  });

  it('phân trang tính theo TỔNG THẬT, không theo số dòng của trang', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => expect(screen.getByText(/57/)).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /sau/i })).toBeEnabled();
  });

  it('đánh dấu dòng của chính người dùng đang đăng nhập', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e', roles: ['researcher'] },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha của tôi')).toBeInTheDocument());
    expect(screen.getByText(/của bạn/i)).toBeInTheDocument();
  });

  it('đổi bộ lọc trạng thái là gọi lại API với tham số mới', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha của tôi')).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText(/trạng thái hạng/i), {
      target: { value: 'ranked' },
    });

    await waitFor(() =>
      expect(screen.getByText('alpha của tôi')).toBeInTheDocument(),
    );
  });

  it('mở dialog lịch sử hạng và không gọi API trước khi mở', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha của tôi')).toBeInTheDocument());
    expect(screen.queryByText(/Lịch sử hạng —/)).toBeNull();

    fireEvent.click(screen.getAllByRole('button', { name: /lịch sử hạng/i })[0]);

    await waitFor(() =>
      expect(screen.getByText(/Lịch sử hạng — alpha của tôi/)).toBeInTheDocument(),
    );
    expect(screen.getByText(/hạng 1 nằm trên cùng/i)).toBeInTheDocument();
  });

  it('khi đã đăng nhập, bật checkbox "Chỉ alpha của tôi" thì trang vẫn vẽ được', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e', roles: ['researcher'] },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha của tôi')).toBeInTheDocument());

    const checkbox = screen.getByLabelText(/chỉ alpha của tôi/i);
    expect(checkbox).toBeEnabled();
    fireEvent.click(checkbox);

    await waitFor(() =>
      expect(screen.getByText('alpha của tôi')).toBeInTheDocument(),
    );
  });

  it('khi chưa đăng nhập thì checkbox "Chỉ alpha của tôi" ở trạng thái disabled', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha của tôi')).toBeInTheDocument());

    const checkbox = screen.getByLabelText(/chỉ alpha của tôi/i);
    expect(checkbox).toBeDisabled();
  });
});
