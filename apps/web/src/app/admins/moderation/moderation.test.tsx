import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import {
  adminMeLeadFixture,
  adminMeModeratorFixture,
  adminTopicsFixture,
  queueFixture,
  removalReasonsFixture,
} from '@/test/msw/admins.handlers';

import AdminModerationPage from './page';
import AdminOverviewPage from '../page';

function renderOverview() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <AdminOverviewPage />
    </QueryClientProvider>,
  );
}

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <AdminModerationPage />
    </QueryClientProvider>,
  );
}

describe('AdminModerationPage', () => {
  it('Confirm disabled khi chọn "Other" chưa có note, enabled khi có note', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeModeratorFixture)),
      http.get('*/api/v1/admins/moderation/queue', () => HttpResponse.json(queueFixture)),
      http.get('*/api/v1/admins/moderation/reasons', () => HttpResponse.json(removalReasonsFixture)),
      http.get('*/api/v1/admins/topics', () => HttpResponse.json(adminTopicsFixture)),
    );

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole('link', { name: 'Why does my decay-10 alpha fail the turnover gate?' }),
      ).toBeInTheDocument(),
    );

    const removeButtons = screen.getAllByRole('button', { name: /^Remove$/i });
    fireEvent.click(removeButtons[0]);

    await waitFor(() => expect(screen.getByRole('heading', { name: /Remove this post\?/i })).toBeInTheDocument());

    const confirmButton = screen.getByRole('button', { name: /^Remove$/i });
    expect(confirmButton).toBeDisabled();

    const otherRadio = screen.getByLabelText(/Other/i);
    fireEvent.click(otherRadio);

    expect(confirmButton).toBeDisabled();
    expect(screen.getByText(/required for "Other"/i)).toBeInTheDocument();

    const noteTextarea = screen.getByPlaceholderText(/Shown to the author/i);
    fireEvent.change(noteTextarea, { target: { value: 'Nội dung quảng cáo sai quy định' } });

    expect(confirmButton).not.toBeDisabled();

    fireEvent.change(noteTextarea, { target: { value: '   ' } });
    expect(confirmButton).toBeDisabled();
  });

  it('gửi đúng body {reason:"spam", note:null}', async () => {
    let capturedBody: unknown = null;

    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeModeratorFixture)),
      http.get('*/api/v1/admins/moderation/queue', () => HttpResponse.json(queueFixture)),
      http.get('*/api/v1/admins/moderation/reasons', () => HttpResponse.json(removalReasonsFixture)),
      http.get('*/api/v1/admins/topics', () => HttpResponse.json(adminTopicsFixture)),
      http.post('*/api/v1/admins/moderation/posts/:postId/remove', async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json({ status: 'ok' });
      }),
    );

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole('link', { name: 'Why does my decay-10 alpha fail the turnover gate?' }),
      ).toBeInTheDocument(),
    );

    const removeButtons = screen.getAllByRole('button', { name: /^Remove$/i });
    fireEvent.click(removeButtons[0]);

    await waitFor(() => expect(screen.getByRole('heading', { name: /Remove this post\?/i })).toBeInTheDocument());

    const spamRadio = screen.getByLabelText(/^Spam$/i);
    fireEvent.click(spamRadio);

    const confirmButton = screen.getByRole('button', { name: /^Remove$/i });
    expect(confirmButton).not.toBeDisabled();

    fireEvent.click(confirmButton);

    await waitFor(() => expect(capturedBody).toEqual({ reason: 'spam', note: null }));
  });

  it('moderator không thấy nút "Restore" ở tab Removed, lead thấy', async () => {
    const removedFixture = {
      items: [
        {
          id: 501,
          kind: 'post',
          post_id: 501,
          post_title: 'Spam post to be restored',
          author_id: 99,
          author_username: 'spammer',
          topic_id: 1,
          topic_name: 'General Discussion',
          excerpt: 'buy cheap items',
          body: 'buy cheap items at http://spam.xyz',
          reason: 'spam',
          note: null,
          removed_by: 2,
          removed_by_username: 'researcher02',
          removed_at: '2026-10-30T03:00:00Z',
          created_at: '2026-10-30T02:00:00Z',
        },
      ],
      total: 1,
      page: 1,
      size: 20,
      pages: 1,
    };

    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeModeratorFixture)),
      http.get('*/api/v1/admins/moderation/queue', () => HttpResponse.json(queueFixture)),
      http.get('*/api/v1/admins/moderation/removed', () => HttpResponse.json(removedFixture)),
      http.get('*/api/v1/admins/moderation/reasons', () => HttpResponse.json(removalReasonsFixture)),
      http.get('*/api/v1/admins/topics', () => HttpResponse.json(adminTopicsFixture)),
    );

    const { unmount } = renderPage();

    await waitFor(() => expect(screen.getByRole('link', { name: /Why does my decay-10/i })).toBeInTheDocument());

    const removedTab = screen.getByRole('button', { name: /Removed/i });
    fireEvent.click(removedTab);

    await waitFor(() => expect(screen.getByText('Spam post to be restored')).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /^Restore$/i })).toBeNull();
    expect(screen.getByText(/Only team leads can restore content\./i)).toBeInTheDocument();

    unmount();

    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeLeadFixture)),
      http.get('*/api/v1/admins/moderation/queue', () => HttpResponse.json(queueFixture)),
      http.get('*/api/v1/admins/moderation/removed', () => HttpResponse.json(removedFixture)),
      http.get('*/api/v1/admins/moderation/reasons', () => HttpResponse.json(removalReasonsFixture)),
      http.get('*/api/v1/admins/topics', () => HttpResponse.json(adminTopicsFixture)),
    );

    renderPage();

    await waitFor(() => expect(screen.getByRole('link', { name: /Why does my decay-10/i })).toBeInTheDocument());

    const removedTabLead = screen.getByRole('button', { name: /Removed/i });
    fireEvent.click(removedTabLead);

    await waitFor(() => expect(screen.getByText('Spam post to be restored')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /^Restore$/i })).toBeInTheDocument();
  });

  it('409 hiện "This content was already removed."', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeModeratorFixture)),
      http.get('*/api/v1/admins/moderation/queue', () => HttpResponse.json(queueFixture)),
      http.get('*/api/v1/admins/moderation/reasons', () => HttpResponse.json(removalReasonsFixture)),
      http.get('*/api/v1/admins/topics', () => HttpResponse.json(adminTopicsFixture)),
      http.post('*/api/v1/admins/moderation/posts/:postId/remove', () => {
        return HttpResponse.json({ detail: 'Post was already removed' }, { status: 409 });
      }),
    );

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole('link', { name: 'Why does my decay-10 alpha fail the turnover gate?' }),
      ).toBeInTheDocument(),
    );

    const removeButtons = screen.getAllByRole('button', { name: /^Remove$/i });
    fireEvent.click(removeButtons[0]);

    await waitFor(() => expect(screen.getByRole('heading', { name: /Remove this post\?/i })).toBeInTheDocument());

    const spamRadio = screen.getByLabelText(/^Spam$/i);
    fireEvent.click(spamRadio);

    const confirmButton = screen.getByRole('button', { name: /^Remove$/i });
    fireEvent.click(confirmButton);

    await waitFor(() =>
      expect(screen.getByText('This content was already removed.')).toBeInTheDocument(),
    );
  });
});

describe('AdminOverviewPage', () => {
  it('hiển thị dashboard, Latest posts và Recent team activity cho lead', async () => {
    const overviewFixture = {
      posts_24h: 14,
      comments_24h: 63,
      posts_7d: 92,
      comments_7d: 418,
      removed_7d: 6,
      latest_posts: queueFixture.items,
      latest_comments: [],
      latest_audit: [
        {
          id: 1,
          action: 'post.remove',
          actor_kind: 'staff' as const,
          actor_user_id: 2,
          actor_username: 'researcher02',
          target_type: 'post',
          target_id: 101,
          reason: 'Spam',
          created_at: '2026-10-30T04:00:00Z',
        },
      ],
    };

    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeLeadFixture)),
      http.get('*/api/v1/admins/overview', () => HttpResponse.json(overviewFixture)),
    );

    renderOverview();

    await waitFor(() => expect(screen.getByText('Overview')).toBeInTheDocument());

    expect(screen.getByRole('button', { name: 'Last 30 days' })).toBeInTheDocument();
    expect(await screen.findByText('Open requests')).toBeInTheDocument();

    expect(screen.getByText('Latest posts')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Why does my decay-10 alpha fail the turnover gate?' }),
    ).toBeInTheDocument();

    expect(screen.getByText('Recent team activity')).toBeInTheDocument();
    expect(screen.getByText('researcher02')).toBeInTheDocument();
  });

  it('moderator vào Overview KHÔNG thấy "Recent team activity"', async () => {
    const overviewFixture = {
      posts_24h: 14,
      comments_24h: 63,
      posts_7d: 92,
      comments_7d: 418,
      removed_7d: 6,
      latest_posts: queueFixture.items,
      latest_comments: [],
      latest_audit: [],
    };

    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeModeratorFixture)),
      http.get('*/api/v1/admins/overview', () => HttpResponse.json(overviewFixture)),
    );

    renderOverview();

    await waitFor(() => expect(screen.getByText('Overview')).toBeInTheDocument());

    expect(screen.getByText('Latest posts')).toBeInTheDocument();

    expect(screen.queryByText('Recent team activity')).not.toBeInTheDocument();
  });
});

