import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import GatePage from './page';
import { adminMe, BASE, dataEngineerMe, server, tiles } from '@/test/handlers';

let search = '';
vi.mock('next/navigation', () => ({
  usePathname: () => '/gate',
  useSearchParams: () => new URLSearchParams(search),
}));

const assign = vi.fn();

beforeEach(() => {
  assign.mockReset();
  sessionStorage.clear();
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...window.location, assign },
  });
});

function renderGate(rd?: string) {
  search = rd === undefined ? '' : `rd=${encodeURIComponent(rd)}`;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <GatePage />
    </QueryClientProvider>
  );
}

describe('trang gate', () => {
  it('chuyển tới rd nguyên văn kể cả query đã escape', async () => {
    renderGate('https://airflow.sunstack.org/dags?tags=a%20b');
    expect(await screen.findByText('Redirecting to Airflow…')).toBeInTheDocument();
    expect(assign).toHaveBeenCalledWith('https://airflow.sunstack.org/dags?tags=a%20b');
  });

  it('bị từ chối: hiện tên service và các ô được phép', async () => {
    renderGate('https://vault.sunstack.org/');
    expect(
      await screen.findByRole('heading', { name: 'You do not have access to Vault' })
    ).toBeInTheDocument();
    expect(within(screen.getByTestId('tiles')).getAllByRole('link')).toHaveLength(6);
    for (const link of within(screen.getByTestId('tiles')).getAllByRole('link')) {
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    }
    expect(assign).not.toHaveBeenCalled();
  });

  it('bị từ chối và không có ô nào: tiêu đề cộng trạng thái rỗng', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json({ ...dataEngineerMe, tiles: [] })));
    renderGate('https://vault.sunstack.org/');
    expect(
      await screen.findByRole('heading', { name: 'You do not have access to Vault' })
    ).toBeInTheDocument();
    expect(screen.getByText('You do not have access to any service')).toBeInTheDocument();
  });

  it('rd xấu: không chuyển, hiện như trang chủ', async () => {
    renderGate('https://evil.com');
    expect(await screen.findByText('Hello de1')).toBeInTheDocument();
    expect(assign).not.toHaveBeenCalled();
  });

  it('rd trỏ chính portal: chuyển tới đó', async () => {
    renderGate('https://portal.sunstack.org/iam');
    await screen.findByText(/Redirecting to/);
    expect(assign).toHaveBeenCalledWith('https://portal.sunstack.org/iam');
  });

  it('lần chuyển thứ hai trong 15s: hiện Thử lại, không chuyển nữa', async () => {
    const rd = 'https://airflow.sunstack.org/home';
    const first = renderGate(rd);
    await screen.findByText('Redirecting to Airflow…');
    first.unmount();
    assign.mockReset();
    renderGate(rd);
    const retry = await screen.findByRole('link', { name: 'Try again' });
    expect(retry).toHaveAttribute('href', rd);
    expect(screen.getByText(/The system just denied Airflow even though you have access/)).toBeInTheDocument();
    expect(assign).not.toHaveBeenCalled();
  });

  it('/me 401: phiên hết hạn', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json({ detail: 'x' }, { status: 401 })));
    renderGate('https://airflow.sunstack.org/');
    expect(await screen.findByText('Session expired')).toBeInTheDocument();
    expect(assign).not.toHaveBeenCalled();
  });

  it('/me 500: hiện lỗi, không chuyển', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json({ detail: 'x' }, { status: 500 })));
    renderGate('https://airflow.sunstack.org/');
    expect(await screen.findByText(/Could not load information/)).toBeInTheDocument();
    expect(assign).not.toHaveBeenCalled();
  });

  it('admin có ô vault thì chuyển tới vault', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json({ ...adminMe, tiles: tiles(['vault']) })));
    renderGate('https://vault.sunstack.org/ui/');
    await screen.findByText('Redirecting to Vault…');
    expect(assign).toHaveBeenCalledWith('https://vault.sunstack.org/ui/');
  });
});
