import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import React from 'react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { queryKeys } from '@/lib/query-keys';

import { useSubmission, useSubmitAlpha } from './submission';

const KET_QUA = {
  status: 'submitted',
  validation_result: {
    decision: 'rejected',
    reason: 'correlated_with:12',
    stage: 1,
    os: { sharpe: 1.5, returns: 0.2, ref_backtest_info: 7 },
    correlation: { max: 0.9, against: 12, correlated: [12], skipped: false },
    settings_used: {},
    checks: [
      {
        stage: 1,
        name: 'POOL_CORRELATION_IS',
        status: 'fail',
        value: 0.9,
        threshold: 0.7,
        detail: { against: 12 },
      },
    ],
  },
};

let duongDanDaGoi: string[] = [];

const server = setupServer(
  http.get('*/api/v1/alphas/:id/submission', ({ params }) => {
    duongDanDaGoi.push(`GET /submission/${params.id}`);
    return HttpResponse.json(KET_QUA);
  }),
  http.post('*/api/v1/alphas/:id/submit', ({ params }) => {
    duongDanDaGoi.push(`POST /submit/${params.id}`);
    return HttpResponse.json({ alpha_id: 1, is_run_id: 2, job_id: 'test-job', status: 'pending' }, { status: 202 });
  }),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  duongDanDaGoi = [];
});
afterAll(() => server.close());

function boc() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: React.ReactNode }) =>
    React.createElement(QueryClientProvider, { client: qc }, children);
  return { qc, wrapper };
}

describe('submission queries', () => {
  it('useSubmission gọi đúng endpoint và trả nguyên validation_result', async () => {
    const { wrapper } = boc();
    const { result } = renderHook(() => useSubmission(7), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(duongDanDaGoi).toContain('GET /submission/7');
    expect(result.current.data?.validation_result?.decision).toBe('rejected');
  });

  it('useSubmitAlpha gọi đúng endpoint submit', async () => {
    const { wrapper } = boc();
    const { result } = renderHook(() => useSubmitAlpha(), { wrapper });
    result.current.mutate(7);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(duongDanDaGoi).toContain('POST /submit/7');
  });

  it('nộp xong thì vô hiệu hoá cache submission -- nếu không, người dùng thấy trạng thái cũ và bấm lại', async () => {
    const { qc, wrapper } = boc();
    const doiCache = vi.spyOn(qc, 'invalidateQueries');
    const { result } = renderHook(() => useSubmitAlpha(), { wrapper });
    result.current.mutate(7);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(doiCache).toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: queryKeys.submission.detail(7) }),
    );
  });
});
