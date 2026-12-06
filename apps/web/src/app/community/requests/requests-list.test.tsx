import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { requestListFixture } from '@/test/msw/requests.handlers';
import { server } from '@/test/msw/server';

import RequestsPage from './page';

function renderPage(client: QueryClient = makeQueryClient()) {
  return render(
    <QueryClientProvider client={client}>
      <RequestsPage />
    </QueryClientProvider>,
  );
}

function captureList() {
  const calls: URLSearchParams[] = [];
  server.use(
    http.get('*/api/v1/requests', ({ request }) => {
      calls.push(new URL(request.url).searchParams);
      return HttpResponse.json(requestListFixture);
    }),
  );
  return calls;
}

describe('trang /community/requests (My requests)', () => {
  it('tiêu đề, dải Requests, ô tìm kiếm, lọc Status và các cột', async () => {
    renderPage();
    expect(await screen.findByRole('heading', { name: 'My requests' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Requests' })).toHaveAttribute('href', '/community/requests');
    expect(screen.getByPlaceholderText('Search requests')).toBeInTheDocument();
    const select = screen.getByLabelText('Status:');
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Any', 'Open', 'Awaiting your reply', 'Solved',
    ]);
    for (const col of ['Subject', 'Id', 'Created', 'Last activity', 'Status']) {
      expect(screen.getByRole('columnheader', { name: new RegExp(col) })).toBeInTheDocument();
    }
  });

  it('ô tìm kiếm có nhãn truy cập được (aria-label)', async () => {
    renderPage();
    expect(await screen.findByLabelText('Search requests')).toBeInTheDocument();
  });

  it('mỗi dòng: subject là link tới chi tiết, #id, nhãn trạng thái', async () => {
    renderPage();
    const link = await screen.findByRole('link', { name: requestListFixture.items[0].subject });
    expect(link).toHaveAttribute('href', '/community/requests/51443');
    expect(screen.getByText('#51443')).toBeInTheDocument();
    expect(screen.getByText('solved')).toHaveAttribute('data-status', 'solved');
    expect(screen.getByText('open')).toHaveAttribute('data-status', 'open');
  });

  it('mặc định gọi API với page=1 và không có status/q', async () => {
    const calls = captureList();
    renderPage();
    await screen.findByText('#51443');
    const q = calls[calls.length - 1];
    expect(q.get('page')).toBe('1');
    expect(q.has('status')).toBe(false);
    expect(q.has('q')).toBe(false);
  });

  it('chọn Status gọi lại với status và về trang 1', async () => {
    const calls = captureList();
    renderPage();
    await screen.findByText('#51443');
    fireEvent.change(screen.getByLabelText('Status:'), { target: { value: 'solved' } });
    await waitFor(() => expect(calls[calls.length - 1].get('status')).toBe('solved'));
    expect(calls[calls.length - 1].get('page')).toBe('1');
  });

  it('gõ vào ô tìm kiếm gọi lại với q (sau debounce)', async () => {
    const calls = captureList();
    renderPage();
    await screen.findByText('#51443');
    fireEvent.change(screen.getByPlaceholderText('Search requests'), { target: { value: 'testing' } });
    await waitFor(() => expect(calls[calls.length - 1].get('q')).toBe('testing'));
    expect(calls[calls.length - 1].get('page')).toBe('1');
  });

  it('trạng thái rỗng: chưa có request / không khớp bộ lọc', async () => {
    server.use(http.get('*/api/v1/requests', () =>
      HttpResponse.json({ items: [], total: 0, page: 1, size: 20, pages: 1 })));
    renderPage();
    expect(await screen.findByText('You have no requests yet.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Status:'), { target: { value: 'open' } });
    expect(await screen.findByText('No requests match your search.')).toBeInTheDocument();
  });

  it('phân trang: Next gọi page=2', async () => {
    const calls: URLSearchParams[] = [];
    server.use(http.get('*/api/v1/requests', ({ request }) => {
      const sp = new URL(request.url).searchParams;
      calls.push(sp);
      return HttpResponse.json({ ...requestListFixture, page: Number(sp.get('page')), pages: 2 });
    }));
    renderPage();
    await screen.findByText('#51443');
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(calls[calls.length - 1].get('page')).toBe('2'));
  });

  it('lỗi API hiện thông báo', async () => {
    server.use(http.get('*/api/v1/requests', () => HttpResponse.json({ detail: 'boom' }, { status: 500 })));
    const client = makeQueryClient();
    client.setDefaultOptions({ queries: { ...client.getDefaultOptions().queries, retry: false } });
    renderPage(client);
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
