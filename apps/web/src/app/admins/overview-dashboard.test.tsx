import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { overviewActivityFixture, overviewStatsFixture } from '@/test/msw/admins.handlers';
import { server } from '@/test/msw/server';
import { OverviewDashboard } from './overview-dashboard';

function renderDashboard() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <OverviewDashboard />
    </QueryClientProvider>,
  );
}

describe('OverviewDashboard', () => {
  it('Summary có Today / Last 7 days / Last 30 days (không có 90), mặc định 7 ngày, gọi API theo kỳ chọn', async () => {
    const requested: string[] = [];
    server.use(
      http.get('*/api/v1/admins/overview/stats', ({ request }) => {
        requested.push(new URL(request.url).searchParams.get('days') ?? '');
        return HttpResponse.json(overviewStatsFixture);
      }),
    );
    renderDashboard();
    expect(await screen.findByText('Summary · last 7 days')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /90/ })).toBeNull();
    await waitFor(() => expect(requested).toEqual(['7']));

    fireEvent.click(screen.getByRole('button', { name: 'Today' }));
    await waitFor(() => expect(requested).toContain('1'));
    expect(screen.getByText('Summary · today')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Last 30 days' }));
    await waitFor(() => expect(requested).toContain('30'));
    expect(screen.getByRole('button', { name: 'Last 30 days' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('so sánh chỉ hiện tăng/giảm: mũi tên xanh khi tăng, đỏ khi giảm', async () => {
    server.use(
      http.get('*/api/v1/admins/overview/stats', () =>
        HttpResponse.json({
          ...overviewStatsFixture,
          current: { posts: 5, comments: 3, removed: 1, requests: 1 },
          previous: { posts: 4, comments: 9, removed: 0, requests: 0 },
        }),
      ),
    );
    const { container } = renderDashboard();
    await waitFor(() => expect(container.querySelectorAll('[data-trend]').length).toBe(4));
    const trends = Array.from(container.querySelectorAll('[data-trend]')) as HTMLElement[];
    expect(trends[0]).toHaveAttribute('data-trend', 'up');
    expect(trends[0]).toHaveTextContent('+1 (+25%)');
    expect(trends[0].style.color).toBe('rgb(26, 127, 55)');
    expect(trends[1]).toHaveAttribute('data-trend', 'down');
    expect(trends[1]).toHaveTextContent('−6 (−67%)');
    expect(trends[1].style.color).toBe('rgb(204, 51, 64)');
    expect(trends[2]).toHaveTextContent(/^\+1$/);
    expect(screen.queryByText(/previous 7 days/)).toBeNull();
    expect(trends[3]).toHaveTextContent(/^\+1$/);
    expect(screen.getByText('1 received')).toBeInTheDocument();
    expect(screen.getByText(/waiting for a reply/)).toHaveTextContent('3 requests are waiting for a reply, the oldest for 2 days');
    expect(screen.getByRole('link', { name: /Open requests/ })).toHaveAttribute('href', '/admins/requests');
  });

  it('bằng kỳ trước thì không có mũi tên, ghi "No change"', async () => {
    renderDashboard();
    expect(await screen.findByText('No change')).toBeInTheDocument();
  });

  it('KPI không có biểu đồ; các khối biểu đồ lớn có mặt', async () => {
    renderDashboard();
    await screen.findByText('No change');
    expect(screen.queryByTestId('mini-chart')).toBeNull();
    expect(screen.getByText('Posts and comments')).toBeInTheDocument();
    expect(screen.getByText(/Removed by reason/)).toBeInTheDocument();
    expect(screen.getByText(/Most active topics/)).toBeInTheDocument();
  });

  it('khi khung có bề rộng thật: biểu đồ chính + tooltip, cột ngang + tooltip', async () => {
    const spy = vi
      .spyOn(Element.prototype, 'getBoundingClientRect')
      .mockReturnValue({ width: 640, height: 260, top: 0, left: 0, right: 640, bottom: 260, x: 0, y: 0, toJSON: () => ({}) });
    const { container } = renderDashboard();
    await screen.findByText('No change');

    const chart = await waitFor(() => {
      const el = container.querySelector('svg[aria-label="Posts and comments, stacked columns"]');
      expect(el).not.toBeNull();
      return el as SVGElement;
    });
    expect(chart.querySelectorAll('path').length).toBeGreaterThan(0);
    fireEvent.mouseEnter(screen.getByTestId('bucket-2026-11-16'));
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('16/11');
    expect(tip).toHaveTextContent('Posts');
    fireEvent.mouseLeave(screen.getByTestId('bucket-2026-11-16'));

    expect(screen.getByText('Spam')).toBeInTheDocument();
    fireEvent.mouseEnter(screen.getByText('Alpha Ideas & Strategy').closest('li') as HTMLElement);
    const barTip = await screen.findByRole('tooltip');
    expect(barTip).toHaveTextContent('Posts');
    expect(barTip).toHaveTextContent('Comments');
    expect(barTip).toHaveTextContent('100% of all in this list');
    spy.mockRestore();
  });

  it('không có request chờ thì báo gọn; không có dữ liệu thì có câu rỗng', async () => {
    server.use(
      http.get('*/api/v1/admins/overview/stats', () =>
        HttpResponse.json({
          ...overviewStatsFixture,
          open_requests: 0,
          oldest_open_request_id: null,
          oldest_open_request_hours: null,
          removed_by_reason: [],
          top_topics: [],
        }),
      ),
    );
    renderDashboard();
    await waitFor(() => expect(screen.getByText('No requests are waiting for a reply.')).toBeInTheDocument());
    expect(screen.getByText('Nothing was removed in this period.')).toBeInTheDocument();
    expect(screen.getByText('No activity in this period.')).toBeInTheDocument();
  });

  it('biểu đồ chính có bộ lọc riêng (mặc định tuần hiện tại) và không bị bộ chọn Summary tác động', async () => {
    const stats: string[] = [];
    const acts: Record<string, string>[] = [];
    server.use(
      http.get('*/api/v1/admins/overview/stats', ({ request }) => {
        stats.push(new URL(request.url).searchParams.get('days') ?? '');
        return HttpResponse.json(overviewStatsFixture);
      }),
      http.get('*/api/v1/admins/overview/activity', ({ request }) => {
        acts.push(Object.fromEntries(new URL(request.url).searchParams));
        return HttpResponse.json(overviewActivityFixture);
      }),
    );
    renderDashboard();
    await waitFor(() => expect(acts.length).toBeGreaterThan(0));
    expect(acts[0].bucket).toBe('day');
    const span = (new Date(acts[0].to).getTime() - new Date(acts[0].from).getTime()) / 86_400_000;
    expect(span).toBe(6);
    expect(new Date(acts[0].from).getUTCDay()).toBe(1);
    const before = acts.length;

    fireEvent.click(screen.getByRole('button', { name: 'Last 30 days' }));
    await waitFor(() => expect(stats).toContain('30'));
    expect(acts.length).toBe(before);

    fireEvent.click(screen.getByRole('button', { name: 'Month' }));
    await waitFor(() => expect(acts.at(-1)?.bucket).toBe('week4'));
    fireEvent.click(screen.getByRole('button', { name: 'Year' }));
    await waitFor(() => expect(acts.at(-1)?.bucket).toBe('month'));
    expect(acts.at(-1)?.from.endsWith('-01-01')).toBe(true);
    expect(acts.at(-1)?.to.endsWith('-12-31')).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Custom' }));
    expect(screen.getByText('Pick a start and an end date to see the chart.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Chart from date'), { target: { value: '2024-03-01' } });
    fireEvent.change(screen.getByLabelText('Chart to date'), { target: { value: '2026-02-01' } });
    await waitFor(() => expect(acts.at(-1)).toMatchObject({ from: '2024-03-01', to: '2026-02-01', bucket: 'year' }));
    fireEvent.change(screen.getByLabelText('Chart from date'), { target: { value: '2026-01-01' } });
    fireEvent.change(screen.getByLabelText('Chart to date'), { target: { value: '2026-01-20' } });
    await waitFor(() => expect(acts.at(-1)).toMatchObject({ from: '2026-01-01', to: '2026-01-20', bucket: 'day' }));
  });
});
