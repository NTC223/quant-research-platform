import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import SimulatorPage from '@/app/iam/simulator/page';
import { BASE, server, users } from '@/test/handlers';
import { renderWithClient } from '@/test/render';

describe('trang Mô phỏng', () => {
  it('hiện Allow, tên policy và statement khớp', async () => {
    let sent: unknown;
    server.use(
      http.get(`${BASE}/users`, () => HttpResponse.json(users)),
      http.post(`${BASE}/simulate`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({
          allowed: true,
          policy: 'DataEngineerAccess',
          statement: 'AllowTools',
          effect: 'Allow',
        });
      })
    );
    renderWithClient(<SimulatorPage />);
    await screen.findByRole('option', { name: 'alice' });
    fireEvent.change(screen.getByLabelText('User'), { target: { value: 'u-1' } });
    fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'airflow:Access' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    const res = await screen.findByTestId('sim-result');
    expect(res).toHaveTextContent('Allow');
    expect(res).toHaveTextContent('DataEngineerAccess');
    expect(res).toHaveTextContent('AllowTools');
    expect(sent).toEqual({ user_id: 'u-1', action: 'airflow:Access' });
  });

  it('hiện Deny mặc định khi không policy nào khớp', async () => {
    server.use(
      http.get(`${BASE}/users`, () => HttpResponse.json(users)),
      http.post(`${BASE}/simulate`, () =>
        HttpResponse.json({ allowed: false, policy: null, statement: null, effect: null })
      )
    );
    renderWithClient(<SimulatorPage />);
    await screen.findByRole('option', { name: 'bob' });
    fireEvent.change(screen.getByLabelText('User'), { target: { value: 'u-2' } });
    fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'vault:Access' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    const res = await screen.findByTestId('sim-result');
    expect(res).toHaveTextContent('Deny');
    expect(res).toHaveTextContent(/no matching policy/i);
  });

  it('kết quả allow có dòng chữ lớn Cho phép', async () => {
    server.use(
      http.get(`${BASE}/users`, () => HttpResponse.json(users)),
      http.post(`${BASE}/simulate`, () => HttpResponse.json({ allowed: true, policy: 'DataEngineerAccess', statement: 'AllowTools', effect: 'Allow' }))
    );
    renderWithClient(<SimulatorPage />);
    await screen.findByRole('option', { name: 'alice' });
    fireEvent.change(screen.getByLabelText('User'), { target: { value: 'u-1' } });
    fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'airflow:Access' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    expect(await screen.findByTestId('sim-result')).toHaveTextContent('Allowed');
  });

  it('kết quả deny có dòng chữ lớn Từ chối', async () => {
    server.use(
      http.get(`${BASE}/users`, () => HttpResponse.json(users)),
      http.post(`${BASE}/simulate`, () => HttpResponse.json({ allowed: false, policy: null, statement: null, effect: null }))
    );
    renderWithClient(<SimulatorPage />);
    await screen.findByRole('option', { name: 'bob' });
    fireEvent.change(screen.getByLabelText('User'), { target: { value: 'u-2' } });
    fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'vault:Access' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    expect(await screen.findByTestId('sim-result')).toHaveTextContent('Denied');
  });
});
