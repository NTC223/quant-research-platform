import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import AuditPage from '@/app/iam/audit/page';
import GroupsPage from '@/app/iam/groups/page';
import { adminMe, BASE, groups, server } from '@/test/handlers';
import { renderWithClient } from '@/test/render';

describe('trang Groups', () => {
  it('liệt kê group; tạo group gửi POST; không có quyền thì không có nút tạo', async () => {
    let created: unknown;
    server.use(
      http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)),
      http.get(`${BASE}/groups`, () => HttpResponse.json(groups)),
      http.post(`${BASE}/groups`, async ({ request }) => {
        created = await request.json();
        return HttpResponse.json({ name: 'QA' });
      })
    );
    renderWithClient(<GroupsPage />);
    expect(await screen.findByText('DataEngineer')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Group name'), { target: { value: 'QA' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create group' }));
    await screen.findByText('DataEngineer');
    expect(created).toEqual({ name: 'QA' });
  });

  it('xoá group qua ConfirmDialog: huỷ không làm gì, xác nhận gọi DELETE một lần', async () => {
    let calls = 0;
    server.use(
      http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)),
      http.get(`${BASE}/groups`, () => HttpResponse.json(groups)),
      http.delete(`${BASE}/groups/DataEngineer`, () => {
        calls += 1;
        return HttpResponse.json({});
      })
    );
    renderWithClient(<GroupsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete DataEngineer' }));
    let dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Delete group DataEngineer?')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(calls).toBe(0);
    fireEvent.click(screen.getByRole('button', { name: 'Delete DataEngineer' }));
    dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete group' }));
    await waitFor(() => expect(calls).toBe(1));
  });

  it('thiếu manageGroups: không có form tạo/xoá', async () => {
    server.use(http.get(`${BASE}/groups`, () => HttpResponse.json(groups)));
    renderWithClient(<GroupsPage />);
    expect(await screen.findByText('DataEngineer')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create group' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Delete/ })).not.toBeInTheDocument();
  });
});

describe('trang Nhật ký', () => {
  it('hiện các dòng nhật ký', async () => {
    server.use(
      http.get(`${BASE}/audit`, ({ request }) => {
        expect(new URL(request.url).searchParams.get('limit')).toBe('100');
        return HttpResponse.json([
          {
            id: 1,
            at: '2026-10-09T01:02:03Z',
            actor_sub: 'u-admin',
            actor_username: 'admin',
            action: 'policy.update',
            target: 'DataEngineerAccess',
            before: { a: 1 },
            after: { a: 2 },
          },
        ]);
      })
    );
    renderWithClient(<AuditPage />);
    expect(await screen.findByText('policy.update')).toBeInTheDocument();
    expect(screen.getByText('admin')).toBeInTheDocument();
    expect(screen.getByText('DataEngineerAccess')).toBeInTheDocument();
  });

  it('nhật ký rỗng hiện trạng thái rỗng', async () => {
    server.use(http.get(`${BASE}/audit`, () => HttpResponse.json([])));
    renderWithClient(<AuditPage />);
    expect(await screen.findByText('No changes recorded yet')).toBeInTheDocument();
  });
});
