import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import { alphaListFixture } from '@/test/msw/alphas.handlers';

const mockUseCurrentUser = vi.fn();
vi.mock('@/lib/use-current-user', () => ({
  useCurrentUser: () => mockUseCurrentUser(),
}));

import AlphasPage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <AlphasPage />
    </QueryClientProvider>,
  );
}

describe('trang /alphas', () => {
  it('vẽ alpha thật từ API, không phải dữ liệu giả', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e', roles: ['researcher'] },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
    expect(screen.queryByText(/3kM8Q45/)).toBeNull();
  });

  it('hiện Sharpe từ metrics, và hiện dấu gạch khi metrics rỗng', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
  });

  it('tab Unsubmitted/Submitted gọi API với đúng param submitted, đổi class active', async () => {
    const seenQueries: string[] = [];
    server.use(
      http.get('*/api/v1/alphas/', ({ request }) => {
        const url = new URL(request.url);
        if (url.searchParams.get('size') !== '20') return HttpResponse.json(alphaListFixture);
        seenQueries.push(url.searchParams.get('submitted') ?? '(vắng mặt)');
        return HttpResponse.json(alphaListFixture);
      }),
    );
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();
    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());

    expect(screen.getByRole('button', { name: 'Unsubmitted' })).toHaveClass('menu-top__item-btn--active');
    expect(screen.getByRole('button', { name: 'Submitted' })).not.toHaveClass('menu-top__item-btn--active');
    await waitFor(() => expect(seenQueries.at(-1)).toBe('false'));

    fireEvent.click(screen.getByRole('button', { name: 'Submitted' }));
    await waitFor(() => expect(seenQueries.at(-1)).toBe('true'));
    expect(screen.getByRole('button', { name: 'Submitted' })).toHaveClass('menu-top__item-btn--active');
    expect(screen.getByRole('button', { name: 'Unsubmitted' })).not.toHaveClass('menu-top__item-btn--active');

    fireEvent.click(screen.getByRole('button', { name: 'Unsubmitted' }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Unsubmitted' })).toHaveClass('menu-top__item-btn--active'),
    );
    expect(screen.getByRole('button', { name: 'Submitted' })).not.toHaveClass('menu-top__item-btn--active');
  });

  it('nút Filter mở/đóng panel menu-bottom__filters, chỉ có duy nhất 1 phần tử mang class đó', async () => {
    mockUseCurrentUser.mockReturnValue({ user: null, isLoading: false });
    renderPage();
    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());

    expect(document.querySelectorAll('.menu-bottom__filters').length).toBe(1);
    expect(document.querySelectorAll('.menu-bottom__filters--active').length).toBe(0);

    fireEvent.click(screen.getByRole('button', { name: 'Filter' }));
    expect(document.querySelectorAll('.menu-bottom__filters--active').length).toBe(1);

    fireEvent.click(screen.getByRole('button', { name: 'Filter' }));
    expect(document.querySelectorAll('.menu-bottom__filters--active').length).toBe(0);
  });

  describe('lọc', () => {
    const asUser = () =>
      mockUseCurrentUser.mockReturnValue({
        user: { id: 7, username: 'cong', email: 'c@d.e', roles: ['researcher'] },
        isLoading: false,
      });

    function captureFilters() {
      const seen: Array<unknown> = [];
      server.use(
        http.get('*/api/v1/alphas/', ({ request }) => {
          const u = new URL(request.url);
          if (u.searchParams.get('size') === '20') {
            const f = u.searchParams.get('filters');
            seen.push(f ? JSON.parse(f) : null);
          }
          return HttpResponse.json(alphaListFixture);
        }),
      );
      return seen;
    }

    it('gõ vào ô lọc cột Sharpe ("> 1") thì gọi lại API với filters', async () => {
      asUser();
      const seen = captureFilters();
      renderPage();
      await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
      expect(seen[0]).toBeNull();

      fireEvent.change(screen.getByLabelText('sharpe filter'), { target: { value: '> 1' } });
      await waitFor(() => expect(seen).toContainEqual([{ field: 'sharpe', op: 'gt', value: 1 }]));
    });

    it('ô lọc Returns đổi % thành tỉ lệ khi gửi (5 nghĩa là 5%)', async () => {
      asUser();
      const seen = captureFilters();
      renderPage();
      await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
      fireEvent.change(screen.getByLabelText('returns filter'), { target: { value: '>= 5' } });
      await waitFor(() => expect(seen).toContainEqual([{ field: 'returns', op: 'gte', value: 0.05 }]));
    });

    it('nút Filter: Add filter tạo chip và gửi filters; xoá chip thì chip biến mất', async () => {
      asUser();
      const seen = captureFilters();
      renderPage();
      await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());

      fireEvent.click(screen.getByRole('button', { name: 'Filter' }));
      const panel = within(document.querySelector('.menu-bottom__filters') as HTMLElement);
      fireEvent.click(panel.getByText('Select filter type'));
      fireEvent.click(panel.getByText('Sharpe'));
      fireEvent.click(panel.getByText('Select an operator'));
      fireEvent.click(panel.getByText('greater than'));
      fireEvent.change(panel.getByLabelText('Filter value'), { target: { value: '2' } });
      fireEvent.click(panel.getByRole('button', { name: 'Add filter' }));

      await waitFor(() => expect(screen.getAllByTestId('filter-chip')).toHaveLength(1));
      expect(screen.getByTestId('filter-chip')).toHaveTextContent('Sharpe greater than 2');
      await waitFor(() => expect(seen).toContainEqual([{ field: 'sharpe', op: 'gt', value: 2 }]));

      fireEvent.click(screen.getByRole('button', { name: /Remove filter/ }));
      await waitFor(() => expect(screen.queryByTestId('filter-chip')).toBeNull());
    });

    it('ô chọn Universe lấy giá trị thật từ /alphas/filter-options và gửi lọc', async () => {
      asUser();
      const seen = captureFilters();
      renderPage();
      await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
      fireEvent.click(document.getElementById('universe') as HTMLElement);
      fireEvent.click(await screen.findByLabelText('TOP1000'));
      fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
      await waitFor(() => expect(seen).toContainEqual([{ field: 'universe', op: 'in', value: ['TOP1000'] }]));
    });
  });
});
