import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';

import PerformancePage from './page';

vi.mock('./performance-chart', () => ({ PerformanceChart: () => <div data-testid="chart" /> }));

function renderPage() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <PerformancePage />
    </QueryClientProvider>,
  );
}

const KEYS = ['displayed_period', 'yesterday', 'current_period', 'previous_period', 'year_to_date', 'total'];

describe('Performance page', () => {
  it('hiện hai khối Submitted/Simulated với đủ 6 dòng tổng hợp', async () => {
    renderPage();
    const submitted = await screen.findByRole('region', { name: 'Submitted Alphas' });
    const simulated = screen.getByRole('region', { name: 'Simulated Alphas' });
    for (const region of [submitted, simulated]) {
      for (const label of ['Displayed Period', 'Yesterday', 'Current period', 'Previous period', 'Year to date', 'Total']) {
        expect(within(region).getByText(label)).toBeInTheDocument();
      }
    }
    expect(within(simulated).getByText('71', { selector: '[data-row="total"] *' })).toBeInTheDocument();
    expect(within(submitted).getByText('1', { selector: '[data-row="total"] *' })).toBeInTheDocument();
  });

  it('hiện khoảng ngày của từng dòng theo định dạng MM/DD/YYYY', async () => {
    renderPage();
    const simulated = await screen.findByRole('region', { name: 'Simulated Alphas' });
    expect(within(simulated).getAllByText('12/15/2025 - 10/05/2026').length).toBeGreaterThan(0);
    expect(within(simulated).getByText('10/04/2026')).toBeInTheDocument();
  });

  it('không có dữ liệu vẫn hiện bảng toàn 0, không vỡ', async () => {
    const empty = {
      by_day: [],
      summary: KEYS.map((key) => ({ key, start: '2026-01-01', end: '2026-10-05', count: 0 })),
    };
    server.use(
      http.get('*/api/v1/profile/performance', () =>
        HttpResponse.json({ from_date: '2026-01-01', to_date: '2026-10-05', submitted: empty, simulated: empty }),
      ),
    );
    renderPage();
    const simulated = await screen.findByRole('region', { name: 'Simulated Alphas' });
    expect(within(simulated).getAllByText('0').length).toBe(6);
  });

  it('hiện lỗi khi API lỗi', async () => {
    server.use(
      http.get('*/api/v1/profile/performance', () => HttpResponse.json({ detail: 'boom' }, { status: 403 })),
    );
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('boom');
  });

  it('kéo thanh trượt thì dòng Displayed Period đổi theo vùng đang xem, các dòng khác giữ nguyên', async () => {
    renderPage();
    const simulated = await screen.findByRole('region', { name: 'Simulated Alphas' });
    const row = () => within(simulated).getByText('Displayed Period').closest('tr') as HTMLElement;
    expect(row()).toHaveTextContent('12/15/2025 - 10/05/2026');
    expect(row()).toHaveTextContent('71');

    fireEvent.keyDown(within(simulated).getByRole('slider', { name: 'Range end' }), { key: 'ArrowLeft' });
    expect(row()).toHaveTextContent('12/15/2025 - 10/04/2026');
    expect(row()).toHaveTextContent('61');
    const total = within(simulated).getByText('Total').closest('tr') as HTMLElement;
    expect(total).toHaveTextContent('71');

    fireEvent.click(within(simulated).getByRole('button', { name: 'Reset zoom' }));
    expect(row()).toHaveTextContent('12/15/2025 - 10/05/2026');
    expect(row()).toHaveTextContent('71');
  });

  it('mỗi khối có thanh trượt riêng, kéo khối này không làm khối kia đổi', async () => {
    renderPage();
    const simulated = await screen.findByRole('region', { name: 'Simulated Alphas' });
    const submitted = screen.getByRole('region', { name: 'Submitted Alphas' });
    fireEvent.keyDown(within(simulated).getByRole('slider', { name: 'Range end' }), { key: 'ArrowLeft' });
    const submittedRow = within(submitted).getByText('Displayed Period').closest('tr') as HTMLElement;
    expect(submittedRow).toHaveTextContent('12/15/2025 - 10/05/2026');
  });
});
