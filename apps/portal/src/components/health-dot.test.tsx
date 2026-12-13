import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { HealthDot, healthView } from './health-dot';
import type { HealthResponse, HealthState } from '@/lib/api';

const resp = (state: HealthState, detail = 'some detail'): HealthResponse => ({
  checked_at: '2026-12-13T10:00:00Z',
  services: { spark: { state, detail } },
});

describe('HealthDot', () => {
  it.each<HealthState>(['up', 'sleeping', 'degraded', 'down', 'unknown'])('trạng thái %s', (state) => {
    render(<HealthDot title="Spark" service="spark" view={{ status: 'ok', services: resp(state, `d-${state}`).services }} />);
    const dot = screen.getByRole('img', { name: `Spark: ${state}` });
    expect(dot).toHaveAttribute('data-state', state);
    expect(dot).toHaveAttribute('title', `d-${state}`);
  });

  it('đang tải thì hiện skeleton', () => {
    render(<HealthDot title="Spark" service="spark" view={{ status: 'loading' }} />);
    expect(screen.getByTestId('health-dot-loading')).toBeInTheDocument();
  });

  it('/health lỗi thì chấm unknown, tooltip Health check unavailable', () => {
    render(<HealthDot title="Spark" service="spark" view={{ status: 'error' }} />);
    expect(screen.getByRole('img', { name: 'Spark: unknown' })).toHaveAttribute('title', 'Health check unavailable');
  });

  it('service vắng trong response thì không vẽ chấm', () => {
    render(<HealthDot title="Vault" service="vault" view={{ status: 'ok', services: resp('up').services }} />);
    expect(screen.queryByRole('img')).toBeNull();
  });
});

describe('healthView', () => {
  const NOW = Date.parse('2026-12-13T10:05:00Z');

  it('một lần refetch lỗi (dữ liệu 30s tuổi) thì giữ dữ liệu cũ', () => {
    const data = resp('up');
    expect(healthView({ data, isError: true, dataUpdatedAt: NOW - 30_000, errorUpdatedAt: NOW })).toEqual({
      status: 'ok',
      services: data.services,
    });
  });

  it('refetch lỗi liên tiếp quá 60s thì thành error', () => {
    const data = resp('up');
    expect(healthView({ data, isError: true, dataUpdatedAt: NOW - 60_001, errorUpdatedAt: NOW })).toEqual({ status: 'error' });
    expect(healthView({ data, isError: true, dataUpdatedAt: NOW - 90_000, errorUpdatedAt: NOW })).toEqual({ status: 'error' });
  });

  it('không lỗi thì dùng dữ liệu, dù cũ', () => {
    const data = resp('up');
    expect(healthView({ data, isError: false, dataUpdatedAt: NOW - 90_000, errorUpdatedAt: 0 }).status).toBe('ok');
  });

  it('lỗi khi chưa có dữ liệu → error; chưa có gì → loading', () => {
    expect(healthView({ isError: true, dataUpdatedAt: 0, errorUpdatedAt: NOW })).toEqual({ status: 'error' });
    expect(healthView({ isError: false, dataUpdatedAt: 0, errorUpdatedAt: 0 })).toEqual({ status: 'loading' });
  });
});
