import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import UserDetailPage from '@/app/iam/users/[id]/page';
import UsersPage from '@/app/iam/users/page';
import { adminMe, BASE, server, users } from '@/test/handlers';
import { renderWithClient } from '@/test/render';

vi.mock('next/navigation', () => ({ useParams: () => ({ id: 'u-1' }) }));

const SECRET = 'Tmp-Pass-9xQ';

async function openRowMenu(username: string) {
  const trigger = await screen.findByRole('button', { name: `Actions for ${username}` });
  fireEvent.keyDown(trigger, { key: 'Enter' });
}

function useAdmin() {
  server.use(
    http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)),
    http.get(`${BASE}/users`, () => HttpResponse.json(users))
  );
}

describe('trang Users', () => {
  it('tạo user: dialog hiện mật khẩu tạm một lần, đóng là mất, không nằm trong cache', async () => {
    useAdmin();
    let posted: unknown;
    server.use(
      http.post(`${BASE}/users`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json({ id: 'u-3', temporary_password: SECRET });
      })
    );
    const { client } = renderWithClient(<UsersPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create user' }));
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'carol' } });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'carol@sunstack.org' } });
    fireEvent.change(screen.getByLabelText('Given name'), { target: { value: 'Carol' } });
    fireEvent.change(screen.getByLabelText('Family name'), { target: { value: 'C' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));

    expect(await screen.findByText(SECRET)).toBeInTheDocument();
    expect(posted).toEqual({
      username: 'carol',
      email: 'carol@sunstack.org',
      first_name: 'Carol',
      last_name: 'C',
    });
    const cached = JSON.stringify([
      client.getQueryCache().getAll().map((q) => q.state.data),
      client.getMutationCache().getAll().map((m) => m.state),
    ]);
    expect(cached).not.toContain(SECRET);

    fireEvent.click(screen.getByRole('button', { name: 'I have saved the password' }));
    await waitFor(() => expect(screen.queryByText(SECRET)).not.toBeInTheDocument());
  });

  it('form Tạo user: Họ (family name) → last_name, Tên (given name) → first_name, hiển thị "Họ Tên"', async () => {
    useAdmin();
    let posted: unknown;
    server.use(
      http.post(`${BASE}/users`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json({ id: 'u-4', temporary_password: SECRET });
      }),
      http.get(`${BASE}/users`, () =>
        HttpResponse.json([
          ...users,
          { id: 'u-4', username: 'manh', email: 'manh@sunstack.org', first_name: 'Mạnh', last_name: 'Nguyễn', enabled: true },
        ])
      )
    );
    renderWithClient(<UsersPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create user' }));
    const họ = screen.getByLabelText('Family name');
    const tên = screen.getByLabelText('Given name');
    expect(họ).toHaveAttribute('autocomplete', 'family-name');
    expect(tên).toHaveAttribute('autocomplete', 'given-name');
    expect(họ.compareDocumentPosition(tên) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'manh' } });
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'manh@sunstack.org' } });
    fireEvent.change(tên, { target: { value: 'Mạnh' } });
    fireEvent.change(họ, { target: { value: 'Nguyễn' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));

    expect(await screen.findByText(SECRET)).toBeInTheDocument();
    expect(posted).toEqual({
      username: 'manh',
      email: 'manh@sunstack.org',
      first_name: 'Mạnh',
      last_name: 'Nguyễn',
    });
    fireEvent.click(screen.getByRole('button', { name: 'I have saved the password' }));
    const row = (await screen.findByText('manh')).closest('tr')!;
    expect(within(row).getByText('Nguyễn Mạnh')).toBeInTheDocument();
  });

  it('me.can.manageUsers=false thì không có nút "Tạo user" và không có thao tác ghi', async () => {
    server.use(http.get(`${BASE}/users`, () => HttpResponse.json(users)));
    renderWithClient(<UsersPage />);
    expect(await screen.findByText('alice')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create user' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Reset password for/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Delete/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Actions for/ })).not.toBeInTheDocument();
  });

  it('đặt lại mật khẩu hiện mật khẩu mới trong dialog', async () => {
    useAdmin();
    server.use(
      http.post(`${BASE}/users/u-1/reset-password`, () =>
        HttpResponse.json({ temporary_password: SECRET })
      )
    );
    renderWithClient(<UsersPage />);
    await openRowMenu('alice');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Reset password for alice' }));
    expect(await screen.findByText(SECRET)).toBeInTheDocument();
  });

  it('bật/tắt user gửi PATCH enabled; lỗi 409 hiện nguyên detail', async () => {
    useAdmin();
    let body: unknown;
    server.use(
      http.patch(`${BASE}/users/u-1`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ detail: 'you cannot lock yourself out' }, { status: 409 });
      })
    );
    renderWithClient(<UsersPage />);
    await openRowMenu('alice');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Disable alice' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('you cannot lock yourself out');
    expect(body).toEqual({ enabled: false });
  });

  it('xoá user qua ConfirmDialog: xác nhận mới gọi DELETE', async () => {
    useAdmin();
    let deleted = 0;
    server.use(
      http.delete(`${BASE}/users/u-1`, () => {
        deleted += 1;
        return new HttpResponse(null, { status: 204 });
      })
    );
    renderWithClient(<UsersPage />);
    await openRowMenu('alice');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Delete alice' }));
    expect(await screen.findByText('Delete user alice?')).toBeInTheDocument();
    expect(deleted).toBe(0);
    fireEvent.click(screen.getByRole('button', { name: 'Delete user' }));
    await waitFor(() => expect(deleted).toBe(1));
  });

  it('Huỷ thì không gọi DELETE', async () => {
    useAdmin();
    let deleted = 0;
    server.use(
      http.delete(`${BASE}/users/u-1`, () => {
        deleted += 1;
        return new HttpResponse(null, { status: 204 });
      })
    );
    renderWithClient(<UsersPage />);
    await openRowMenu('alice');
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Delete alice' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByText('Delete user alice?')).not.toBeInTheDocument());
    expect(deleted).toBe(0);
  });

  it('trạng thái hiện badge Đang bật / Vô hiệu hoá', async () => {
    useAdmin();
    renderWithClient(<UsersPage />);
    const aliceRow = (await screen.findByText('alice')).closest('tr')!;
    const bobRow = (await screen.findByText('bob')).closest('tr')!;
    expect(within(aliceRow).getByText('Enabled')).toBeInTheDocument();
    expect(within(bobRow).getByText('Disabled')).toBeInTheDocument();
  });

  it('danh sách rỗng hiện EmptyState "Chưa có user nào" với nút "Tạo user" khi có quyền', async () => {
    server.use(
      http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)),
      http.get(`${BASE}/users`, () => HttpResponse.json([]))
    );
    renderWithClient(<UsersPage />);
    expect(await screen.findByText('No users yet')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Create user' }).length).toBeGreaterThan(0);
  });

  it('chi tiết user: bỏ khỏi group qua ConfirmDialog, xác nhận mới gọi DELETE', async () => {
    useAdmin();
    let deleted = 0;
    server.use(
      http.get(`${BASE}/users/u-1`, () =>
        HttpResponse.json({ ...users[0], groups: ['DataEngineer'], policies: [] })
      ),
      http.get(`${BASE}/users/u-1/effective`, () => HttpResponse.json([])),
      http.delete(`${BASE}/users/u-1/groups/DataEngineer`, () => {
        deleted += 1;
        return new HttpResponse(null, { status: 204 });
      })
    );
    renderWithClient(<UserDetailPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove from DataEngineer' }));
    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getByText('Remove alice from DataEngineer?')).toBeInTheDocument();
    expect(deleted).toBe(0);
    fireEvent.click(dialog.getByRole('button', { name: 'Remove from group' }));
    await waitFor(() => expect(deleted).toBe(1));
  });
});
