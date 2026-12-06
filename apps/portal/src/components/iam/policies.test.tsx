import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import PolicyDetailPage from '@/app/iam/policies/[name]/page';
import PoliciesPage from '@/app/iam/policies/page';
import { adminMe, BASE, policies, server } from '@/test/handlers';
import { renderWithClient } from '@/test/render';

vi.mock('next/navigation', () => ({ useParams: () => ({ name: 'DataEngineerAccess' }) }));

beforeEach(() => {
  server.use(
    http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)),
    http.get(`${BASE}/policies`, () => HttpResponse.json(policies))
  );
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe('trang Policies', () => {
  it('policy locked không có nút sửa/xoá; policy thường có', async () => {
    renderWithClient(<PoliciesPage />);
    const locked = (await screen.findByText('AdministratorAccess')).closest('tr')!;
    expect(within(locked).queryByRole('link', { name: /Edit/ })).not.toBeInTheDocument();
    expect(within(locked).queryByRole('button', { name: /Delete/ })).not.toBeInTheDocument();
    expect(within(locked).getByText('Locked')).toBeInTheDocument();
    const normal = screen.getByText('DataEngineerAccess').closest('tr')!;
    expect(within(normal).getByRole('link', { name: /Edit/ })).toHaveAttribute(
      'href',
      '/iam/policies/DataEngineerAccess'
    );
    expect(within(normal).getByRole('button', { name: /Delete/ })).toBeInTheDocument();
  });

  it('xoá policy đang được gắn: API 409 thì hiện thông báo', async () => {
    server.use(
      http.delete(`${BASE}/policies/DataEngineerAccess`, () =>
        HttpResponse.json(
          { detail: 'policy DataEngineerAccess is attached — detach it first' },
          { status: 409 }
        )
      )
    );
    renderWithClient(<PoliciesPage />);
    const row = (await screen.findByText('DataEngineerAccess')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: /Delete/ }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete policy' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('is attached');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('Huỷ xoá policy thì không gọi DELETE', async () => {
    let called = false;
    server.use(
      http.delete(`${BASE}/policies/DataEngineerAccess`, () => {
        called = true;
        return HttpResponse.json({});
      })
    );
    renderWithClient(<PoliciesPage />);
    const row = (await screen.findByText('DataEngineerAccess')).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: /Delete/ }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Delete policy DataEngineerAccess?')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(called).toBe(false);
  });

  it('không có quyền managePolicies thì không có Tạo/Sửa/Xoá', async () => {
    server.use(
      http.get(`${BASE}/me`, () =>
        HttpResponse.json({ ...adminMe, can: { ...adminMe.can, managePolicies: false } })
      )
    );
    renderWithClient(<PoliciesPage />);
    await screen.findByText('DataEngineerAccess');
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Create policy' })).toBeNull());
    expect(screen.queryByRole('link', { name: /Edit/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Delete/ })).not.toBeInTheDocument();
  });

  it('lưu policy: gửi PUT với document đã sửa; 422 hiện nguyên detail', async () => {
    server.use(
      http.get(`${BASE}/policies/DataEngineerAccess`, () =>
        HttpResponse.json({ ...policies[1], attachments: [{ principal_type: 'group', principal_id: 'DataEngineer' }] })
      )
    );
    let body: { document: { Statement: { Action: string[] }[] } } | undefined;
    server.use(
      http.put(`${BASE}/policies/DataEngineerAccess`, async ({ request }) => {
        body = (await request.json()) as typeof body;
        return HttpResponse.json(
          { detail: "action 'foo:Bar' is not in the catalog" },
          { status: 422 }
        );
      })
    );
    renderWithClient(<PolicyDetailPage />);
    fireEvent.click(await screen.findByLabelText('trino:Access'));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "action 'foo:Bar' is not in the catalog"
    );
    expect(body!.document.Statement[0].Action).toEqual(['airflow:Access', 'spark:Access', 'trino:Access']);
    expect(screen.getByText('group: DataEngineer')).toBeInTheDocument();
  });

  it('lưu policy thành công không hiện alert', async () => {
    server.use(
      http.get(`${BASE}/policies/DataEngineerAccess`, () => HttpResponse.json({ ...policies[1], attachments: [] })),
      http.put(`${BASE}/policies/DataEngineerAccess`, () => HttpResponse.json({}))
    );
    renderWithClient(<PolicyDetailPage />);
    fireEvent.click(await screen.findByLabelText('trino:Access'));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Saved.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('policy locked ở trang chi tiết: chỉ đọc, không có nút Lưu', async () => {
    server.use(
      http.get(`${BASE}/policies/DataEngineerAccess`, () =>
        HttpResponse.json({ ...policies[0], attachments: [] })
      )
    );
    renderWithClient(<PolicyDetailPage />);
    await screen.findByLabelText('trino:Access');
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
  });

  it('JSON hỏng ở trang chi tiết thì nút Lưu bị khoá, sửa lại thì mở', async () => {
    server.use(
      http.get(`${BASE}/policies/DataEngineerAccess`, () => HttpResponse.json({ ...policies[1], attachments: [] }))
    );
    renderWithClient(<PolicyDetailPage />);
    await screen.findByLabelText('trino:Access');
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'JSON' }), { button: 0 });
    const area = screen.getByLabelText('Policy JSON') as HTMLTextAreaElement;
    const good = area.value;
    fireEvent.change(area, { target: { value: '{"Version": ' } });
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    fireEvent.change(area, { target: { value: good } });
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
  });

  it('JSON hỏng trong hộp Tạo policy thì nút Tạo bị khoá', async () => {
    renderWithClient(<PoliciesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create policy' }));
    fireEvent.change(screen.getByLabelText('Policy name'), { target: { value: 'NewOne' } });
    expect(screen.getByRole('button', { name: 'Create' })).toBeEnabled();
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'JSON' }), { button: 0 });
    fireEvent.change(screen.getByLabelText('Policy JSON'), { target: { value: '[' } });
    expect(screen.getByRole('button', { name: 'Create' })).toBeDisabled();
  });
});
