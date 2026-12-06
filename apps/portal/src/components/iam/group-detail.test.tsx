import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import GroupDetailPage from '@/app/iam/groups/[name]/page';
import { adminMe, BASE, policies, server, users } from '@/test/handlers';
import { renderWithClient } from '@/test/render';

vi.mock('next/navigation', () => ({ useParams: () => ({ name: 'DataEngineer' }) }));

const detail = {
  name: 'DataEngineer',
  members: [{ id: 'u-1', username: 'alice', email: 'alice@sunstack.org' }],
  policies: ['DataEngineerAccess'],
};

function use(me: typeof adminMe = adminMe) {
  server.use(
    http.get(`${BASE}/me`, () => HttpResponse.json(me)),
    http.get(`${BASE}/groups/DataEngineer`, () => HttpResponse.json(detail)),
    http.get(`${BASE}/users`, () => HttpResponse.json(users)),
    http.get(`${BASE}/policies`, () => HttpResponse.json(policies))
  );
}

describe('trang chi tiết Group', () => {
  it('hiện thành viên và policy', async () => {
    use();
    renderWithClient(<GroupDetailPage />);
    expect(await screen.findByText('alice@sunstack.org')).toBeInTheDocument();
    expect(screen.getByText('DataEngineerAccess')).toBeInTheDocument();
  });

  it('thêm thành viên gửi PUT đúng URL', async () => {
    use();
    let url = '';
    server.use(
      http.put(`${BASE}/users/:id/groups/:group`, ({ request }) => {
        url = new URL(request.url).pathname;
        return HttpResponse.json({});
      })
    );
    renderWithClient(<GroupDetailPage />);
    await screen.findByText('alice@sunstack.org');
    const sel = await screen.findByLabelText('Add member');
    await screen.findByRole('option', { name: 'bob' });
    expect(screen.queryByRole('option', { name: 'alice' })).not.toBeInTheDocument();
    fireEvent.change(sel, { target: { value: 'u-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(url).toBe('/api/iam/users/u-2/groups/DataEngineer'));
  });

  it('bỏ khỏi group gửi DELETE', async () => {
    use();
    let url = '';
    server.use(
      http.delete(`${BASE}/users/:id/groups/:group`, ({ request }) => {
        url = new URL(request.url).pathname;
        return HttpResponse.json({});
      })
    );
    renderWithClient(<GroupDetailPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove from group' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove from group' }));
    await waitFor(() => expect(url).toBe('/api/iam/users/u-1/groups/DataEngineer'));
  });

  it('Huỷ bỏ thành viên thì không gọi DELETE', async () => {
    use();
    let called = false;
    server.use(
      http.delete(`${BASE}/users/:id/groups/:group`, () => {
        called = true;
        return HttpResponse.json({});
      })
    );
    renderWithClient(<GroupDetailPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove from group' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Remove alice from DataEngineer?')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(called).toBe(false);
  });

  it('bỏ thành viên bị 409 → dialog đóng, alert hiện detail, không có dialog còn mở', async () => {
    use();
    server.use(
      http.delete(`${BASE}/users/:id/groups/:group`, () =>
        HttpResponse.json({ detail: 'you cannot lock yourself out' }, { status: 409 })
      )
    );
    renderWithClient(<GroupDetailPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove from group' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove from group' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('you cannot lock yourself out');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('group không có thành viên → EmptyState "Group này chưa có thành viên"', async () => {
    use();
    server.use(
      http.get(`${BASE}/groups/DataEngineer`, () => HttpResponse.json({ ...detail, members: [] }))
    );
    renderWithClient(<GroupDetailPage />);
    expect(await screen.findByText('This group has no members')).toBeInTheDocument();
    expect(screen.getByText('Add users so they receive the policies attached to this group.')).toBeInTheDocument();
  });

  it('thiếu manageUsers: không có điều khiển thêm/bỏ', async () => {
    use({ ...adminMe, can: { ...adminMe.can, manageUsers: false } });
    renderWithClient(<GroupDetailPage />);
    await screen.findByText('alice@sunstack.org');
    expect(screen.queryByRole('button', { name: 'Remove from group' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Add member')).not.toBeInTheDocument();
  });

  it('409 khi bỏ thành viên hiện detail', async () => {
    use();
    server.use(
      http.delete(`${BASE}/users/:id/groups/:group`, () =>
        HttpResponse.json({ detail: 'you cannot lock yourself out' }, { status: 409 })
      )
    );
    renderWithClient(<GroupDetailPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove from group' }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove from group' }));
    expect(await screen.findByText(/you cannot lock yourself out/)).toBeInTheDocument();
  });

  it('gỡ policy gửi DELETE attachments', async () => {
    use();
    let body: unknown;
    server.use(
      http.delete(`${BASE}/attachments`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({});
      })
    );
    renderWithClient(<GroupDetailPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Detach DataEngineerAccess' }));
    await waitFor(() =>
      expect(body).toEqual({ policy: 'DataEngineerAccess', principal_type: 'group', principal_id: 'DataEngineer' })
    );
  });
});
