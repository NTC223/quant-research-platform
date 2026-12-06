import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { beforeEach, describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import { userActivityFixture, userProfileFixture } from '@/test/msw/community.handlers';

import UserProfilePage from './page';

function renderPage(username = 'cong') {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <UserProfilePage params={Promise.resolve({ username })} />
    </QueryClientProvider>,
  );
}

describe('trang /community/users/[username]', () => {
  it('banner: tên (không có @), Total/Last activity, Member since, Votes; không có Follow/Articles', async () => {
    renderPage();

    expect(await screen.findByRole('heading', { name: 'cong' })).toBeInTheDocument();
    expect(screen.queryByText('@cong')).toBeNull();
    for (const label of ['Total activity', 'Last activity', 'Member since', 'Votes']) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(
      screen.getByText(String(userProfileFixture.post_count + userProfileFixture.comment_count)),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Follow/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Articles/i })).toBeNull();
  });

  it('giữ link ← Community, nằm phía trên tên người dùng', async () => {
    renderPage();

    const heading = await screen.findByRole('heading', { name: 'cong' });
    const back = screen.getByRole('link', { name: /← Community/ });
    expect(back).toHaveAttribute('href', '/community');
    expect(back).toHaveClass('text-[#333333]');
    expect(back.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('thanh tab: Activity overview, Badges (0), Posts (n), Comments (n)', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'cong' });

    expect(screen.getByRole('button', { name: 'Activity overview' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Badges (0)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: `Posts (${userProfileFixture.post_count})` })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: `Comments (${userProfileFixture.comment_count})` })).toBeInTheDocument();
  });

  it('Activity overview: tiêu đề, "Latest activity by", dòng "cong commented" và thẻ comment', async () => {
    renderPage();

    expect(await screen.findByRole('heading', { name: 'Activity overview' })).toBeInTheDocument();
    expect(screen.getByText('Latest activity by cong')).toBeInTheDocument();
    expect(await screen.findByText(/commented/)).toBeInTheDocument();
    expect(screen.getByText(userActivityFixture.items[0].post_title)).toBeInTheDocument();
    expect(screen.getByText('General Discussion')).toBeInTheDocument();
    expect(screen.getByText(userActivityFixture.items[0].body_excerpt)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View comment' })).toHaveAttribute(
      'href',
      '/community/posts/10#comment-100',
    );
    expect(screen.getByText(/1 vote\b/)).toBeInTheDocument();
  });

  it('Activity overview: mục post hiện "created a post", tiêu đề là link tới bài', async () => {
    server.use(
      http.get('*/api/v1/community/users/:username/activity', () =>
        HttpResponse.json({
          ...userActivityFixture,
          items: [{ ...userActivityFixture.items[0], kind: 'post', item_id: 10, vote_count: 0 }],
        }),
      ),
    );
    renderPage();

    expect(await screen.findByText(/created a post/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: userActivityFixture.items[0].post_title })).toHaveAttribute(
      'href',
      '/community/posts/10',
    );
    expect(screen.getByText(/0 votes/)).toBeInTheDocument();
  });

  it('Activity overview: mục post hiện số comment của bài, đúng số ít/số nhiều', async () => {
    server.use(
      http.get('*/api/v1/community/users/:username/activity', () =>
        HttpResponse.json({
          ...userActivityFixture,
          items: [
            { ...userActivityFixture.items[0], kind: 'post', item_id: 10, post_comment_count: 6 },
            { ...userActivityFixture.items[0], kind: 'post', item_id: 11, post_id: 11, post_comment_count: 1 },
          ],
        }),
      ),
    );
    renderPage();

    expect(await screen.findByText('6 comments')).toBeInTheDocument();
    expect(screen.getByText('1 comment')).toBeInTheDocument();
  });

  it('Activity overview: mục comment KHÔNG hiện số comment (chỉ votes)', async () => {
    renderPage();
    await screen.findByText(/commented/);
    expect(screen.queryByText(/\d+ comments?$/)).toBeNull();
  });

  describe('tab Posts / Comments dùng endpoint activity (kind + sort)', () => {
    const calls: URLSearchParams[] = [];
    const postItem = { ...userActivityFixture.items[0], kind: 'post', item_id: 10, vote_count: 3, post_comment_count: 1, body_excerpt: 'nội dung bài' };
    const commentItem = userActivityFixture.items[0];

    beforeEach(() => {
      calls.length = 0;
      server.use(
        http.get('*/api/v1/community/users/:username/activity', ({ request }) => {
          const q = new URL(request.url).searchParams;
          calls.push(q);
          const items = q.get('kind') === 'post' ? [postItem] : q.get('kind') === 'comment' ? [commentItem] : [postItem, commentItem];
          return HttpResponse.json({ items, total: items.length, page: 1, size: 20, pages: 1 });
        }),
      );
    });

    async function openTab(name: RegExp) {
      renderPage();
      await screen.findByRole('heading', { name: 'cong' });
      fireEvent.click(screen.getByRole('button', { name }));
    }

    function openSortMenu(label: RegExp) {
      fireEvent.keyDown(screen.getByRole('button', { name: label }), { key: 'Enter' });
    }

    it('Posts: tiêu đề, "Recent activity by", thẻ bài (breadcrumb, đoạn trích, comment, votes), gọi kind=post&sort=recent', async () => {
      await openTab(/^Posts/);

      expect(await screen.findByRole('heading', { name: 'Posts' })).toBeInTheDocument();
      expect(screen.getByText('Recent activity by cong')).toBeInTheDocument();
      expect(await screen.findByRole('link', { name: postItem.post_title })).toHaveAttribute('href', '/community/posts/10');
      expect(screen.getByText('General Discussion')).toBeInTheDocument();
      expect(screen.getByText('nội dung bài')).toBeInTheDocument();
      expect(screen.getByText('1 comment')).toBeInTheDocument();
      expect(screen.getByText('3 votes')).toBeInTheDocument();
      expect(screen.queryByText(/followers/)).toBeNull();
      const last = calls[calls.length - 1];
      expect(last.get('kind')).toBe('post');
      expect(last.get('sort')).toBe('recent');
    });

    it('Posts: dropdown có Recent activity / Newest / Most votes / Most comments; chọn Newest gọi lại với sort=newest, page=1', async () => {
      await openTab(/^Posts/);
      await screen.findByRole('link', { name: postItem.post_title });

      openSortMenu(/Sort by recent activity/);
      for (const name of ['Recent activity', 'Newest', 'Most votes', 'Most comments']) {
        expect(await screen.findByRole('menuitem', { name })).toBeInTheDocument();
      }
      fireEvent.click(screen.getByRole('menuitem', { name: 'Newest' }));

      expect(await screen.findByRole('button', { name: /Sort by newest/ })).toBeInTheDocument();
      const last = calls[calls.length - 1];
      expect(last.get('kind')).toBe('post');
      expect(last.get('sort')).toBe('newest');
      expect(last.get('page')).toBe('1');
    });

    it('Comments: thẻ theo mẫu (breadcrumb tới bài, View comment · tên · thời gian · votes), gọi kind=comment', async () => {
      await openTab(/^Comments/);

      expect(await screen.findByRole('heading', { name: 'Comments' })).toBeInTheDocument();
      expect(screen.getByText('Recent activity by cong')).toBeInTheDocument();
      expect(await screen.findByText('General Discussion')).toBeInTheDocument();
      expect(screen.getByRole('link', { name: commentItem.post_title })).toHaveAttribute('href', '/community/posts/10');
      expect(screen.getByText(commentItem.body_excerpt)).toBeInTheDocument();
      expect(screen.getByRole('link', { name: 'View comment' })).toHaveAttribute('href', '/community/posts/10#comment-100');
      expect(screen.getByText('1 vote')).toBeInTheDocument();
      expect(calls[calls.length - 1].get('kind')).toBe('comment');
    });

    it('Comments: dropdown không có Most comments', async () => {
      await openTab(/^Comments/);
      await screen.findByText('General Discussion');

      openSortMenu(/Sort by recent activity/);
      expect(await screen.findByRole('menuitem', { name: 'Most votes' })).toBeInTheDocument();
      expect(screen.queryByRole('menuitem', { name: 'Most comments' })).toBeNull();
    });

    it('đổi tab đặt lại sort về Recent activity', async () => {
      await openTab(/^Posts/);
      await screen.findByRole('link', { name: postItem.post_title });
      openSortMenu(/Sort by recent activity/);
      fireEvent.click(await screen.findByRole('menuitem', { name: 'Most votes' }));
      await screen.findByRole('button', { name: /Sort by most votes/ });

      fireEvent.click(screen.getByRole('button', { name: /^Comments/ }));
      expect(await screen.findByRole('button', { name: /Sort by recent activity/ })).toBeInTheDocument();
    });
  });

  it('bấm tab Badges hiện empty-state tĩnh', async () => {
    renderPage();
    await screen.findByRole('heading', { name: 'cong' });

    screen.getByRole('button', { name: /Badges/i }).click();
    expect(await screen.findByText('No badges yet.')).toBeInTheDocument();
  });

  it('hiện trạng thái lỗi khi username không tồn tại (404)', async () => {
    server.use(
      http.get('*/api/v1/community/users/:username', () =>
        HttpResponse.json({ detail: 'User not found' }, { status: 404 }),
      ),
    );
    renderPage('khong-ton-tai');

    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  function mockActivityWith(item: Record<string, unknown>) {
    server.use(
      http.get('*/api/v1/community/users/:username/activity', () =>
        HttpResponse.json({ items: [item], total: 1, page: 1, size: 20, pages: 1 }),
      ),
    );
  }

  it('tab Posts hiện huy hiệu "Removed" và lý do nếu bài bị gỡ', async () => {
    mockActivityWith({
      ...userActivityFixture.items[0], kind: 'post', item_id: 10, post_id: 10,
      post_title: 'Bài viết vi phạm', body_excerpt: '',
      removal: { reason: 'spam', label: 'Spam', note: null },
    });
    renderPage('cong');
    await screen.findByRole('heading', { name: 'cong' });
    fireEvent.click(screen.getByRole('button', { name: /^Posts/ }));

    expect(await screen.findByRole('link', { name: 'Bài viết vi phạm' })).toBeInTheDocument();
    expect(screen.getByText('Removed')).toBeInTheDocument();
    expect(screen.getByText(/Removed by a moderator: Spam/)).toBeInTheDocument();
  });

  it('tab Comments hiện huy hiệu "Removed" nếu bình luận bị gỡ, vẫn còn link View comment', async () => {
    mockActivityWith({
      ...userActivityFixture.items[0], body_excerpt: '',
      removal: { reason: 'harassment', label: 'Harassment', note: null },
    });
    renderPage('cong');
    await screen.findByRole('heading', { name: 'cong' });
    fireEvent.click(screen.getByRole('button', { name: /^Comments/ }));

    expect(await screen.findByText('Removed')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View comment' })).toBeInTheDocument();
  });

  it('item không bị gỡ thì không có huy hiệu Removed', async () => {
    renderPage('cong');
    await screen.findByRole('heading', { name: 'cong' });
    fireEvent.click(screen.getByRole('button', { name: /^Comments/ }));
    expect(await screen.findByRole('link', { name: 'View comment' })).toBeInTheDocument();
    expect(screen.queryByText('Removed')).toBeNull();
  });
});

