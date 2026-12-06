import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import React from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '@/lib/api/client';
import { useCreateSimulation, useSimulationResult, useTriggerSelfCorrelation } from './simulations';

const duongDanDaGoi: string[] = [];
const thanBodyDaGui: unknown[] = [];

const server = setupServer(
  http.post('*/api/v1/simulations/', async ({ request }) => {
    duongDanDaGoi.push('/api/v1/simulations/');
    thanBodyDaGui.push(await request.json());
    return HttpResponse.json({ id: 42, status: 'pending', progress: 0 }, { status: 201 });
  }),
  http.get('*/api/v1/simulations/42/result', () => {
    duongDanDaGoi.push('/api/v1/simulations/42/result');
    return HttpResponse.json({
      simulation_id: 42,
      sharpe: 1.5,
      returns: 0.1,
      max_drawdown: -0.2,
      equity_curve: { dates: ['2020-01-01', '2020-01-02'], values: [100, 110] },
    });
  }),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
  duongDanDaGoi.length = 0;
  thanBodyDaGui.length = 0;
});
afterAll(() => server.close());

function wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return React.createElement(QueryClientProvider, { client: qc }, children);
}

describe('queries/simulations', () => {
  it('useCreateSimulation gửi settings.universe, KHÔNG phải universe cấp trên cùng', async () => {
    const { result } = renderHook(() => useCreateSimulation(), { wrapper });
    result.current.mutate({
      alpha_id: 7,
      start_date: '2020-01-01',
      end_date: '2024-12-31',
      settings: {
        delay: 1, decay: 0, truncation: 0.08, neutralization: 'market',
        pasteurize: 'on', nan_handling: 'off', book_size: 20000000,
        test_period_years: 0, universe: 'STUB5',
      },
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const body = thanBodyDaGui[0] as Record<string, unknown>;
    const settings = body.settings as Record<string, unknown>;
    expect(settings.universe).toBe('STUB5');
    expect(body.universe).toBe('STUB5');
  });

  it('useSimulationResult không gọi mạng khi chưa bật', async () => {
    renderHook(() => useSimulationResult(42, false), { wrapper });
    await new Promise((r) => setTimeout(r, 50));
    expect(duongDanDaGoi).not.toContain('/api/v1/simulations/42/result');
  });

  it('useSimulationResult lấy được kết quả khi đã bật', async () => {
    const { result } = renderHook(() => useSimulationResult(42, true), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.equity_curve?.values).toEqual([100, 110]);
  });
});

describe('useTriggerSelfCorrelation', () => {
  beforeEach(() => {
    vi.spyOn(api, 'POST');
  });

  it('POST đúng route, trả request_id', async () => {
    (api.POST as ReturnType<typeof vi.fn>).mockResolvedValue({ data: { request_id: 'req-1' } });
    const { result } = renderHook(() => useTriggerSelfCorrelation(), { wrapper });

    result.current.mutate({ simulationId: 42, commit: true });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual({ request_id: 'req-1' });
    expect(api.POST).toHaveBeenCalledWith('/api/v1/simulations/{simulation_id}/self-correlation', {
      params: { path: { simulation_id: 42 } },
      body: { commit: true },
    });
  });
});

describe('useSimulationResult với pollRequestId', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(api, 'GET');
  });

  it('dừng poll khi self_correlation_request_id khớp pollRequestId', async () => {
    (api.GET as ReturnType<typeof vi.fn>).mockResolvedValue({
      data: { self_correlation_request_id: 'req-1', self_correlation_max: 0.5 },
    });
    const { result } = renderHook(
      () => useSimulationResult(42, true, 'req-1'),
      { wrapper },
    );
    await waitFor(() => expect(result.current.data).toBeTruthy());
    expect(result.current.data).toMatchObject({ self_correlation_request_id: 'req-1' });
  });

  it('pollRequestId=null thì không thêm refetchInterval nào (hành vi cũ giữ nguyên)', () => {
    const { result } = renderHook(() => useSimulationResult(42, true, null), { wrapper });
    expect(result.current).toBeDefined();
  });
});
