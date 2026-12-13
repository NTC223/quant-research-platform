import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { act } from 'react';
import { describe, expect, it, vi } from 'vitest';

import Home from './page';
import { adminMe, BASE, dataEngineerMe, server } from '@/test/handlers';
import { renderWithClient } from '@/test/render';

function renderHome() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Home />
    </QueryClientProvider>
  );
}

describe('trang chủ portal', () => {
  it('user DataEngineer thấy đúng 6 ô, không có Vault, không có link IAM', async () => {
    renderHome();
    const grid = await screen.findByTestId('tiles');
    const links = within(grid).getAllByRole('link');
    expect(links.map((a) => a.getAttribute('href'))).toEqual(
      ['airflow', 'flower', 'spark', 'trino', 'minio', 'grafana'].map(
        (s) => `https://${s}.sunstack.org`
      )
    );
    expect(screen.queryByText('Vault')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'IAM' })).not.toBeInTheDocument();
    expect(screen.getByText('de1')).toBeInTheDocument();
  });

  it('admin thấy 11 ô và link IAM', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)));
    renderHome();
    const grid = await screen.findByTestId('tiles');
    expect(within(grid).getAllByRole('link')).toHaveLength(11);
    expect(within(grid).getByRole('link', { name: /Vault/ })).toHaveAttribute(
      'href',
      'https://vault.sunstack.org'
    );
    expect(screen.getByRole('link', { name: 'IAM' })).toHaveAttribute('href', '/iam');
  });

  it('đăng xuất trỏ về oauth2/sign_out với rd là logout của Keycloak', async () => {
    renderHome();
    const out = await screen.findByRole('link', { name: /Log out/ });
    expect(out).toHaveAttribute(
      'href',
      '/oauth2/sign_out?rd=' +
        encodeURIComponent(
          'https://login.sunstack.org/realms/internal/protocol/openid-connect/logout'
        )
    );
  });

  it('/me 401 hiện "Phiên đăng nhập hết hạn" kèm link /oauth2/start', async () => {
    server.use(http.get(`${BASE}/me`, () => new HttpResponse(null, { status: 401 })));
    renderHome();
    expect(await screen.findByText('Session expired')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /log in/i })).toHaveAttribute(
      'href',
      '/oauth2/start'
    );
  });

  it('hiện lời chào và tên các tầng có ô', async () => {
    renderHome();
    expect(await screen.findByRole('heading', { name: 'Hello de1' })).toBeInTheDocument();
    for (const name of ['Orchestration', 'Storage & query', 'Observability']) {
      expect(screen.getByRole('heading', { name })).toBeInTheDocument();
    }
    expect(screen.queryByRole('heading', { name: 'Security' })).not.toBeInTheDocument();
  });

  it('mỗi ô có mô tả', async () => {
    renderHome();
    expect(await screen.findByText('Schedule and run pipelines')).toBeInTheDocument();
  });

  it('không có ô nào thì hiện EmptyState', async () => {
    server.use(
      http.get(`${BASE}/me`, () => HttpResponse.json({ ...dataEngineerMe, tiles: [] }))
    );
    renderHome();
    expect(
      await screen.findByText('You do not have access to any service')
    ).toBeInTheDocument();
    expect(
      screen.getByText('Ask an admin to attach a policy to you or your group.')
    ).toBeInTheDocument();
  });

  it('hiện chấm health của từng ô và chú giải', async () => {
    server.use(
      http.get(`${BASE}/health`, () =>
        HttpResponse.json({
          checked_at: '2026-12-13T10:00:00Z',
          services: {
            spark: { state: 'sleeping', detail: 'Asleep (replicas=0)' },
            airflow: { state: 'up', detail: '1/1 ready' },
          },
        })
      )
    );
    renderHome();
    expect(await screen.findByRole('img', { name: 'Spark: sleeping' })).toHaveAttribute(
      'title',
      'Asleep (replicas=0)'
    );
    expect(screen.getByRole('img', { name: 'Airflow: up' })).toBeInTheDocument();
    expect(screen.getByText('Sleeping')).toBeInTheDocument();
  });

  it('/health lỗi 500 thì ô vẫn hiện, chấm unknown', async () => {
    server.use(http.get(`${BASE}/health`, () => new HttpResponse(null, { status: 500 })));
    renderHome();
    const grid = await screen.findByTestId('tiles');
    expect(within(grid).getAllByRole('link')).toHaveLength(6);
    expect(await screen.findByRole('img', { name: 'Spark: unknown' })).toBeInTheDocument();
  });

  it('thành công rồi refetch lỗi liên tiếp quá 60s thì chấm tự chuyển unknown', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    try {
      const t0 = Date.parse('2026-12-13T10:00:00Z');
      vi.setSystemTime(t0);
      server.use(
        http.get(`${BASE}/health`, () =>
          HttpResponse.json({
            checked_at: '2026-12-13T10:00:00Z',
            services: { spark: { state: 'up', detail: '1/1 ready' } },
          })
        )
      );
      const { client } = renderWithClient(<Home />);
      expect(await screen.findByRole('img', { name: 'Spark: up' })).toBeInTheDocument();

      server.use(http.get(`${BASE}/health`, () => new HttpResponse(null, { status: 500 })));
      for (const [sec, expected] of [
        [30, 'Spark: up'],
        [61, 'Spark: unknown'],
        [91, 'Spark: unknown'],
      ] as const) {
        vi.setSystemTime(t0 + sec * 1000);
        await act(() => client.refetchQueries({ queryKey: ['iam', 'health'] }));
        expect(await screen.findByRole('img', { name: expected })).toBeInTheDocument();
      }
    } finally {
      vi.useRealTimers();
    }
  });
});
