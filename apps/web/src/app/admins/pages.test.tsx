import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import AdminAuditPage from './audit/page';
import AdminFaqPage from './faq/page';
import AdminStaffPage from './staff/page';
import AdminTopicsPage from './topics/page';

vi.mock('next/navigation', () => ({
  usePathname: () => '/admins/topics',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
}));

function renderWithClient(ui: React.ReactElement) {
  const client = makeQueryClient();
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe('Admin Subpages (/admins/topics, /admins/staff, /admins/faq, /admins/audit)', () => {
  it('moderator vào /admins/topics -> xem được danh sách, không có nút tạo/sửa', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 2, username: 'researcher02', role: 'moderator' }),
      ),
    );

    renderWithClient(<AdminTopicsPage />);

    await waitFor(() => {
      expect(screen.getByText(/Click a topic to see its posts/)).toBeInTheDocument();
    });
    expect(screen.queryByRole('button', { name: 'New topic' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
  });

  it('Staff: lead nhập "ab" -> gọi candidates, bấm "Make moderator" gửi {user_id}; dòng lead không có nút Revoke', async () => {
    let grantPayload: unknown = null;
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/staff', () =>
        HttpResponse.json({
          items: [
            {
              user_id: 1,
              username: 'researcher01',
              full_name: 'Nguyen Van A',
              email: 'researcher01@sunstack.org',
              role: 'lead',
              granted_by: null,
              granted_by_username: null,
              granted_at: '2026-10-30T00:00:00Z',
              revoked_at: null,
              revoked_by: null,
            },
            {
              user_id: 2,
              username: 'researcher02',
              full_name: 'Tran Thi B',
              email: 'researcher02@sunstack.org',
              role: 'moderator',
              granted_by: 1,
              granted_by_username: 'researcher01',
              granted_at: '2026-10-30T01:00:00Z',
              revoked_at: null,
              revoked_by: null,
            },
          ],
        }),
      ),
      http.get('*/api/v1/admins/staff/candidates', ({ request }) => {
        const url = new URL(request.url);
        const q = url.searchParams.get('q');
        if (q === 'ab') {
          return HttpResponse.json({
            items: [
              {
                user_id: 4,
                username: 'researcher04',
                email: 'researcher04@sunstack.org',
                full_name: 'Pham Van D',
                active_role: null,
              },
            ],
          });
        }
        return HttpResponse.json({ items: [] });
      }),
      http.post('*/api/v1/admins/staff', async ({ request }) => {
        grantPayload = await request.json();
        return HttpResponse.json(
          {
            user_id: 4,
            username: 'researcher04',
            role: 'moderator',
            granted_by: 1,
            granted_at: '2026-10-30T02:00:00Z',
          },
          { status: 201 },
        );
      }),
    );

    renderWithClient(<AdminStaffPage />);

    await waitFor(() => {
      expect(screen.getAllByText('researcher01').length).toBeGreaterThan(0);
    });

    expect(screen.queryByText('Managed internally')).toBeNull();
    const revokeButtons = screen.getAllByRole('button', { name: 'Revoke' });
    expect(revokeButtons).toHaveLength(1);

    const searchInput = screen.getByPlaceholderText(/Search users by username or email/i);
    fireEvent.change(searchInput, { target: { value: 'ab' } });

    await waitFor(() => {
      expect(screen.getByText('researcher04@sunstack.org')).toBeInTheDocument();
    });

    const makeModBtn = screen.getByRole('button', { name: 'Make moderator' });
    fireEvent.click(makeModBtn);

    await waitFor(() => {
      expect(grantPayload).toEqual({ user_id: 4 });
    });
  });

  it('Staff: nút Search kích hoạt tìm kiếm ngay lập tức', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/staff', () =>
        HttpResponse.json({ items: [] }),
      ),
      http.get('*/api/v1/admins/staff/candidates', ({ request }) => {
        const url = new URL(request.url);
        const q = url.searchParams.get('q');
        if (q === 'immediate') {
          return HttpResponse.json({
            items: [
              {
                user_id: 99,
                username: 'immediate_user',
                email: 'imm@example.com',
                full_name: 'Imm User',
                active_role: null,
              },
            ],
          });
        }
        return HttpResponse.json({ items: [] });
      }),
    );

    renderWithClient(<AdminStaffPage />);

    const searchInput = await screen.findByPlaceholderText(/Search users by username or email/i);
    fireEvent.change(searchInput, { target: { value: 'immediate' } });
    const searchBtn = screen.getByRole('button', { name: 'Search' });
    fireEvent.click(searchBtn);

    expect(await screen.findByText('immediate_user')).toBeInTheDocument();
  });

  it('FAQ: moderator không thấy nút "New category" nhưng thấy "New article"', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 2, username: 'researcher02', role: 'moderator' }),
      ),
      http.get('*/api/v1/admins/faq/categories', () =>
        HttpResponse.json({
          items: [
            {
              id: 1,
              name: 'Simulation settings',
              slug: 'simulation-settings',
              description: 'FAQ about simulations',
              parent_id: null,
              sort_order: 10,
              article_count: 8,
              child_count: 0,
            },
          ],
        }),
      ),
      http.get('*/api/v1/admins/faq/articles', () =>
        HttpResponse.json({
          items: [
            {
              id: 1,
              category_id: 1,
              title: 'How is turnover computed?',
              slug: 'how-is-turnover-computed',
              is_promoted: true,
              sort_order: 10,
              updated_at: '2026-10-30T00:00:00Z',
            },
          ],
        }),
      ),
    );

    renderWithClient(<AdminFaqPage />);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'FAQ' })).toBeInTheDocument();
    });

    expect(screen.queryByRole('button', { name: 'New category' })).toBeNull();
    expect(screen.getByText('Only team leads can change categories.')).toBeInTheDocument();

    expect(screen.getByRole('button', { name: 'New article' })).toBeInTheDocument();
  });

  it('Audit: lead thấy bộ lọc Actor, moderator không', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/audit', () =>
        HttpResponse.json({
          items: [
            {
              id: 1,
              actor_user_id: 2,
              actor_username: 'researcher02',
              actor_kind: 'staff',
              action: 'post.remove',
              target_type: 'post',
              target_id: 101,
              before: { title: 'Test' },
              after: { deleted_at: '2026-10-30T04:00:00Z' },
              reason: 'Spam',
              created_at: '2026-10-30T04:00:00Z',
            },
          ],
          total: 1,
          page: 1,
          size: 50,
          pages: 1,
        }),
      ),
    );

    const { unmount } = renderWithClient(<AdminAuditPage />);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Audit log' })).toBeInTheDocument();
      expect(screen.getByText('Every action taken in the admin area.')).toBeInTheDocument();
    });

    expect(screen.getByRole('option', { name: 'All people' })).toBeInTheDocument();

    unmount();

    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 2, username: 'researcher02', role: 'moderator' }),
      ),
    );

    renderWithClient(<AdminAuditPage />);

    await waitFor(() => {
      expect(screen.getByText('Your own actions in the admin area.')).toBeInTheDocument();
    });

    expect(screen.queryByRole('option', { name: 'All people' })).toBeNull();
  });

  it('sửa topic: form không còn ô slug, body PATCH không có khoá "slug"', async () => {
    let patchPayload: Record<string, unknown> | null = null;
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/topics', () =>
        HttpResponse.json({
          items: [
            {
              id: 10,
              name: 'General Discussion',
              slug: 'general-discussion',
              description: 'General forum chat',
              sort_order: 10,
              post_count: 5,
            },
          ],
        }),
      ),
      http.patch('*/api/v1/admins/topics/:id', async ({ request }) => {
        patchPayload = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          id: 10,
          name: 'General Discussion Updated',
          slug: 'general-discussion-auto',
          description: 'General forum chat',
          sort_order: 10,
          post_count: 5,
        });
      }),
    );

    renderWithClient(<AdminTopicsPage />);

    await waitFor(() => {
      expect(screen.getByText('General Discussion')).toBeInTheDocument();
    });

    const editBtn = screen.getByRole('button', { name: 'Edit' });
    fireEvent.click(editBtn);

    expect(screen.getByRole('heading', { name: 'Edit topic' })).toBeInTheDocument();

    expect(screen.queryByPlaceholderText('e.g. general-discussion')).toBeNull();

    const saveBtn = screen.getByRole('button', { name: 'Save' });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(patchPayload).not.toBeNull();
    });

    expect(patchPayload).toHaveProperty('name', 'General Discussion');
    expect(patchPayload).toHaveProperty('description', 'General forum chat');
    expect(patchPayload).not.toHaveProperty('slug');
    expect('slug' in (patchPayload || {})).toBe(false);
  });

  it('Topics: PATCH trả 409 {detail:"Slug already in use"} -> thấy chữ đó trong dialog và dialog vẫn mở', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/topics', () =>
        HttpResponse.json({
          items: [
            {
              id: 10,
              name: 'General Discussion',
              slug: 'general-discussion',
              description: 'General forum chat',
              sort_order: 10,
              post_count: 5,
            },
          ],
        }),
      ),
      http.patch('*/api/v1/admins/topics/:id', () => {
        return HttpResponse.json({ detail: 'Slug already in use' }, { status: 409 });
      }),
    );

    renderWithClient(<AdminTopicsPage />);

    await waitFor(() => {
      expect(screen.getByText('General Discussion')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(screen.getByRole('heading', { name: 'Edit topic' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(screen.getByText('Slug already in use')).toBeInTheDocument();
    });
    expect(screen.getByRole('heading', { name: 'Edit topic' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('heading', { name: 'Edit topic' })).toBeNull();
    expect(screen.queryByText('Slug already in use')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(screen.getByRole('heading', { name: 'Edit topic' })).toBeInTheDocument();
    expect(screen.queryByText('Slug already in use')).toBeNull();
  });

  it('Topics: lead thấy nút Delete bật cho topic có post_count > 0, popup nói rõ cannot be undone, Cancel không gọi API, Delete permanently gọi DELETE đúng id', async () => {
    let deletedId: string | null = null;
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/topics', () =>
        HttpResponse.json({
          items: [
            {
              id: 10,
              name: 'General Discussion',
              slug: 'general-discussion',
              description: 'General forum chat',
              sort_order: 10,
              post_count: 5,
              hidden_at: null,
            },
          ],
        }),
      ),
      http.delete('*/api/v1/admins/topics/:id', ({ params }) => {
        deletedId = String(params.id);
        return new HttpResponse(null, { status: 204 });
      }),
    );

    renderWithClient(<AdminTopicsPage />);

    await waitFor(() => {
      expect(screen.getByText('General Discussion')).toBeInTheDocument();
    });

    const deleteBtn = screen.getByRole('button', { name: 'Delete' });
    expect(deleteBtn).not.toBeDisabled();

    fireEvent.click(deleteBtn);

    expect(screen.getByRole('heading', { name: 'Delete topic permanently?' })).toBeInTheDocument();
    expect(screen.getByText(/cannot be undone/i)).toBeInTheDocument();
    expect(screen.getAllByText('General Discussion')).toHaveLength(2);

    const cancelBtn = screen.getByRole('button', { name: 'Cancel' });
    fireEvent.click(cancelBtn);
    expect(screen.queryByRole('heading', { name: 'Delete topic permanently?' })).toBeNull();
    expect(deletedId).toBeNull();

    fireEvent.click(deleteBtn);
    const confirmBtn = screen.getByRole('button', { name: 'Delete permanently' });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(deletedId).toBe('10');
    });
  });

  it('FAQ: lỗi tạo/sửa category (409 "Category cycle detected") hiện TRONG modal category', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/faq/categories', () =>
        HttpResponse.json({
          items: [
            {
              id: 1,
              name: 'Simulations',
              slug: 'simulations',
              description: 'Sim info',
              parent_id: null,
              sort_order: 10,
              article_count: 2,
              child_count: 0,
            },
          ],
        }),
      ),
      http.get('*/api/v1/admins/faq/articles', () => HttpResponse.json({ items: [] })),
      http.patch('*/api/v1/admins/faq/categories/:id', () => {
        return HttpResponse.json({ detail: 'Category cycle detected' }, { status: 409 });
      }),
    );

    renderWithClient(<AdminFaqPage />);

    await waitFor(() => {
      expect(screen.getByText('Simulations')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(screen.getByRole('heading', { name: 'Edit category' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(screen.getByText('Category cycle detected')).toBeInTheDocument();
    });
    expect(screen.getByRole('heading', { name: 'Edit category' })).toBeInTheDocument();
  });

  it('FAQ: dropdown chọn cha ở mode edit/move loại chính category đó và toàn bộ hậu duệ của nó', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/faq/categories', () =>
        HttpResponse.json({
          items: [
            {
              id: 1,
              name: 'Root A',
              slug: 'root-a',
              description: null,
              parent_id: null,
              sort_order: 10,
              article_count: 0,
              child_count: 2,
            },
            {
              id: 2,
              name: 'Child A1',
              slug: 'child-a1',
              description: null,
              parent_id: 1,
              sort_order: 10,
              article_count: 0,
              child_count: 1,
            },
            {
              id: 3,
              name: 'Grandchild A1.1',
              slug: 'grandchild-a1-1',
              description: null,
              parent_id: 2,
              sort_order: 10,
              article_count: 0,
              child_count: 0,
            },
            {
              id: 4,
              name: 'Root B',
              slug: 'root-b',
              description: null,
              parent_id: null,
              sort_order: 20,
              article_count: 0,
              child_count: 0,
            },
          ],
        }),
      ),
      http.get('*/api/v1/admins/faq/articles', () => HttpResponse.json({ items: [] })),
    );

    renderWithClient(<AdminFaqPage />);

    await waitFor(() => {
      expect(screen.getByText('Root A')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Move…' }));
    expect(screen.getByRole('heading', { name: 'Move category' })).toBeInTheDocument();

    const options = screen.getAllByRole('option').map((o) => o.textContent);
    expect(options).toContain('None (top-level)');
    expect(options).toContain('Root B');
    expect(options).not.toContain('Root A');
    expect(options).not.toContain('Child A1');
    expect(options).not.toContain('Grandchild A1.1');
  });

  it('Topics: lead bấm Hide -> POST /hide, dòng topic đã ẩn hiện nhãn Hidden và nút Show', async () => {
    let hidden = false;
    let hitId: string | null = null;
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'researcher01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/topics', () =>
        HttpResponse.json({
          items: [
            {
              id: 10,
              name: 'General Discussion',
              slug: 'general-discussion',
              description: null,
              sort_order: 10,
              post_count: 5,
              hidden_at: hidden ? '2026-11-16T03:00:00Z' : null,
            },
          ],
        }),
      ),
      http.post('*/api/v1/admins/topics/:id/hide', ({ params }) => {
        hitId = String(params.id);
        hidden = true;
        return HttpResponse.json({ id: 10, hidden_at: '2026-11-16T03:00:00Z' });
      }),
    );

    renderWithClient(<AdminTopicsPage />);
    await waitFor(() => expect(screen.getByText('Visible')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Hide' }));

    await waitFor(() => expect(screen.getByText('Hidden')).toBeInTheDocument());
    expect(hitId).toBe('10');
    expect(screen.getByRole('button', { name: 'Show' })).toBeInTheDocument();
  });

  it('Staff: bấm History mở danh sách đợt', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'lead01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/staff', () =>
        HttpResponse.json({
          items: [
            {
              user_id: 2,
              username: 'moderator01',
              full_name: 'Mod One',
              email: 'mod01@example.com',
              role: 'moderator',
              granted_by: 1,
              granted_by_username: 'lead01',
              granted_at: '2026-11-01T00:00:00Z',
              revoked_at: null,
              revoked_by: null,
              terms: [
                {
                  id: 2,
                  role: 'moderator',
                  granted_by: 1,
                  granted_by_username: 'lead01',
                  granted_at: '2026-11-01T00:00:00Z',
                  revoked_by: null,
                  revoked_by_username: null,
                  revoked_at: null,
                },
                {
                  id: 1,
                  role: 'moderator',
                  granted_by: 1,
                  granted_by_username: 'lead01',
                  granted_at: '2026-10-01T00:00:00Z',
                  revoked_by: 1,
                  revoked_by_username: 'lead01',
                  revoked_at: '2026-10-20T00:00:00Z',
                },
              ],
            },
          ],
        }),
      ),
    );

    renderWithClient(<AdminStaffPage />);

    await waitFor(() => {
      expect(screen.getByText('moderator01')).toBeInTheDocument();
    });

    const historyBtn = screen.getByRole('button', { name: /History/ });
    fireEvent.click(historyBtn);

    await waitFor(() => {
      expect(screen.getByText('Active')).toBeInTheDocument();
    });
    expect(screen.getAllByText('2026-11-01').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('2026-10-01')).toBeInTheDocument();
    expect(screen.getByText('2026-10-20')).toBeInTheDocument();
    expect(screen.getAllByText('lead01').length).toBeGreaterThanOrEqual(2);
  });

  it('Staff: thứ tự dòng theo API được giữ nguyên', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'lead01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/staff', () =>
        HttpResponse.json({
          items: [
            {
              user_id: 3,
              username: 'user_third',
              full_name: 'User Third',
              email: 'third@example.com',
              role: 'moderator',
              granted_by: 1,
              granted_by_username: 'granter_x',
              granted_at: '2026-09-01T00:00:00Z',
              revoked_at: '2026-09-20T00:00:00Z',
              revoked_by: 1,
              terms: [],
            },
            {
              user_id: 1,
              username: 'user_first',
              full_name: 'User First',
              email: 'first@example.com',
              role: 'lead',
              granted_by: null,
              granted_by_username: null,
              granted_at: '2026-10-01T00:00:00Z',
              revoked_at: null,
              revoked_by: null,
              terms: [],
            },
            {
              user_id: 2,
              username: 'user_second',
              full_name: 'User Second',
              email: 'second@example.com',
              role: 'moderator',
              granted_by: 1,
              granted_by_username: 'granter_x',
              granted_at: '2026-10-15T00:00:00Z',
              revoked_at: null,
              revoked_by: null,
              terms: [],
            },
          ],
        }),
      ),
    );

    renderWithClient(<AdminStaffPage />);

    await waitFor(() => {
      expect(screen.getByText('user_third')).toBeInTheDocument();
    });

    const rows = screen.getAllByRole('row');
    expect(rows[1]).toHaveTextContent('user_third');
    expect(rows[2]).toHaveTextContent('user_first');
    expect(rows[3]).toHaveTextContent('user_second');
  });

  it('Audit: ô lọc người có hai nhóm Current và Former', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'lead01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/staff', () =>
        HttpResponse.json({
          items: [
            {
              user_id: 1,
              username: 'active_staff',
              full_name: 'Active Staff',
              email: 'active@example.com',
              role: 'lead',
              granted_by: null,
              granted_by_username: null,
              granted_at: '2026-10-01T00:00:00Z',
              revoked_at: null,
              revoked_by: null,
              terms: [],
            },
            {
              user_id: 2,
              username: 'former_staff',
              full_name: 'Former Staff',
              email: 'former@example.com',
              role: 'moderator',
              granted_by: 1,
              granted_by_username: 'active_staff',
              granted_at: '2026-09-01T00:00:00Z',
              revoked_at: '2026-09-20T00:00:00Z',
              revoked_by: 1,
              terms: [],
            },
          ],
        }),
      ),
      http.get('*/api/v1/admins/audit', () =>
        HttpResponse.json({ items: [], total: 0, page: 1, size: 50, pages: 1 }),
      ),
    );

    renderWithClient(<AdminAuditPage />);

    const actorSelect = await screen.findByLabelText('Filter by actor');
    const currentGroup = actorSelect.querySelector('optgroup[label="Current"]');
    const formerGroup = actorSelect.querySelector('optgroup[label="Former"]');
    expect(currentGroup).not.toBeNull();
    expect(formerGroup).not.toBeNull();
    expect(currentGroup).toHaveTextContent('active_staff');
    expect(formerGroup).toHaveTextContent('former_staff');
  });

  it('Audit: chọn role gửi actor_role lên query', async () => {
    let capturedActorRole: string | null = null;
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'lead01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/audit', ({ request }) => {
        const url = new URL(request.url);
        capturedActorRole = url.searchParams.get('actor_role');
        return HttpResponse.json({ items: [], total: 0, page: 1, size: 50, pages: 1 });
      }),
    );

    renderWithClient(<AdminAuditPage />);

    const roleSelect = await screen.findByLabelText('Filter by role at the time');
    fireEvent.change(roleSelect, { target: { value: 'moderator' } });

    await waitFor(() => {
      expect(capturedActorRole).toBe('moderator');
    });
  });

  it('Audit: cột Actor hiện role tại thời điểm', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () =>
        HttpResponse.json({ user_id: 1, username: 'lead01', role: 'lead' }),
      ),
      http.get('*/api/v1/admins/audit', () =>
        HttpResponse.json({
          items: [
            {
              id: 1,
              actor_user_id: 1,
              actor_username: 'lead01',
              actor_kind: 'staff',
              actor_role_at_time: 'lead',
              action: 'topic.create',
              target_type: 'topic',
              target_id: 10,
              before: null,
              after: { name: 'New Topic' },
              reason: null,
              created_at: '2026-10-30T04:00:00Z',
            },
          ],
          total: 1,
          page: 1,
          size: 50,
          pages: 1,
        }),
      ),
    );

    renderWithClient(<AdminAuditPage />);

    await waitFor(() => {
      expect(screen.getByText('lead01')).toBeInTheDocument();
    });

    const actorCell = screen.getByText('lead01').closest('td');
    expect(actorCell).toHaveTextContent('Team lead');
  });
});
