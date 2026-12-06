import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import { alphaDetailFixture } from '@/test/msw/alphas.handlers';

const push = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, replace: vi.fn(), back: vi.fn() }),
}));

import AlphaDetailPage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <AlphaDetailPage params={Promise.resolve({ id: '1' })} />
    </QueryClientProvider>,
  );
}

describe('trang /alphas/[id]', () => {
  it('hiện tên, trạng thái và raw_code của alpha', async () => {
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
    expect(screen.getByText('-ts_rank(close, 20)')).toBeInTheDocument();
    expect(screen.getByText('draft')).toBeInTheDocument();
    expect(screen.queryByText('Category')).not.toBeInTheDocument();
    expect(screen.queryByText('Color')).not.toBeInTheDocument();
  });

  it('sửa tên rồi lưu thì gọi PATCH và hiện tên mới', async () => {
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /sửa/i }));
    fireEvent.change(screen.getByLabelText(/tên/i), { target: { value: 'tên mới' } });
    fireEvent.click(screen.getByRole('button', { name: /lưu/i }));

    await waitFor(() => expect(screen.getByText('tên mới')).toBeInTheDocument());
  });

  it('không có nút xoá alpha trên trang chi tiết (user chốt không cho xoá alpha)', async () => {
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /xoá/i })).not.toBeInTheDocument();
  });

  it('có kết quả simulate thì hiện lưới chỉ số WorldQuant, bảng theo năm và biểu đồ PnL', async () => {
    server.use(
      http.get('*/api/v1/alphas/:id', () =>
        HttpResponse.json({
          ...alphaDetailFixture,
          metrics: {
            sharpe: 2.71,
            returns: 0.0555,
            max_drawdown: -0.0199,
            turnover: 0.421,
            fitness: 3.14,
            margin: 0.0015,
            fitness_rating: 'strong',
            yearly_metrics: { '2022': { sharpe: 1.1, returns: 0.02, max_drawdown: -0.03 } },
            daily_returns: { dates: ['2022-01-01', '2022-01-02'], values: [100, 150] },
          },
        }),
      ),
    );
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());

    expect(screen.getAllByText('2.71').length).toBeGreaterThan(0);
    expect(screen.getAllByText('5.55%').length).toBeGreaterThan(0);
    expect(screen.getAllByText('-1.99%').length).toBeGreaterThan(0);
    expect(screen.getByText('42.1%')).toBeInTheDocument();
    expect(screen.getByText('3.14')).toBeInTheDocument();
    expect(screen.getByText('15.00 bps')).toBeInTheDocument();
    expect(screen.getByText('strong')).toBeInTheDocument();
    expect(screen.getByText('2022')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('pnl-chart')).toBeInTheDocument());
  });

  it('chưa có kết quả simulate nào thì không hiện lưới chỉ số hay biểu đồ PnL', async () => {
    renderPage();

    await waitFor(() => expect(screen.getByText('alpha thử')).toBeInTheDocument());
    expect(screen.queryByTestId('pnl-chart')).not.toBeInTheDocument();
    expect(screen.queryByText('Fitness')).not.toBeInTheDocument();
  });
});
