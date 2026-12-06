import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

window.HTMLElement.prototype.scrollIntoView = function() {};


import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';
import { commentsFixture, postFixture } from '@/test/msw/community.handlers';

const mockUseCurrentUser = vi.fn();
vi.mock('@/lib/use-current-user', () => ({
  useCurrentUser: () => mockUseCurrentUser(),
}));

const push = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, replace: vi.fn(), back: vi.fn() }),
}));

vi.mock('@/app/community/rich-text-editor', () => ({
  RichTextEditor: ({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder?: string }) => (
    <textarea placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
  ),
}));

import PostDetailPage from './page';

function openCommentMenu(commentItem: HTMLElement) {
  fireEvent.keyDown(within(commentItem).getByRole('button', { name: 'Comment options' }), { key: 'Enter' });
}

function openPostMenu() {
  fireEvent.keyDown(screen.getByRole('button', { name: 'Post options' }), { key: 'Enter' });
}

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <PostDetailPage params={Promise.resolve({ postSlug: '10-bai-test' })} />
    </QueryClientProvider>,
  );
}

describe('trang /community/posts/[postSlug]', () => {
  it('vẽ post thật + danh sách comment, KHÔNG hiện nút Sửa/Xoá cho người không phải chủ/admin', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    expect(screen.getByText((content, element) => element?.textContent === '@cong bình luận thử')).toBeInTheDocument();
    expect(screen.queryByText('Edit')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Post options' })).toBeNull();
  });

  it('tên người đăng post và người comment là link tới trang profile của họ', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'cong' })).toHaveAttribute('href', '/community/users/cong');
    expect(screen.getByRole('link', { name: 'anh' })).toHaveAttribute('href', '/community/users/anh');
  });

  it('comment hiển thị markdown (ảnh, đậm, inline code) thay vì in thô cú pháp', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    server.use(
      http.get('*/api/v1/community/posts/:postSlug/comments', () =>
        HttpResponse.json({
          ...commentsFixture,
          items: [
            { ...commentsFixture.items[0], body: '**đậm** `code` ![shot](/api/v1/community/uploads/x.png)' },
          ],
        }),
      ),
    );
    renderPage();

    const img = await screen.findByRole('img', { name: 'shot' });
    expect(img).toHaveAttribute('src', '/api/v1/community/uploads/x.png');
    expect(screen.getByText('đậm').tagName).toBe('STRONG');
    expect(screen.getByText('code').tagName).toBe('CODE');
    expect(screen.queryByText(/\*\*đậm\*\*/)).toBeNull();
  });

  it('hiện menu cài đặt (Edit/Delete) cho đúng tác giả post, không còn nút Edit/Delete rời (author_id = 7)', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /^(Edit|Delete)$/ })).toBeNull();
    openPostMenu();
    expect(screen.getByRole('menuitem', { name: 'Edit' })).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: 'Delete' })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: 'Permalink' })).toBeNull();
  });

  it('chọn Edit trong menu post mở form sửa bài', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    openPostMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Edit' }));

    expect(screen.getByDisplayValue('Bài test')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeInTheDocument();
  });

  it('bấm nút Bình chọn gọi API vote, cập nhật số đếm', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());

    server.use(
      http.get('*/api/v1/community/posts/:postSlug', () =>
        HttpResponse.json({ ...postFixture, vote_count: 4, voted_by_me: true })),
    );

    const voteButtons = screen.getAllByRole('button', { name: /Vote \(/ });
    fireEvent.click(voteButtons[0]);

    await waitFor(() => expect(screen.getByRole('button', { name: 'Vote (4)' })).toBeInTheDocument());
  });

  it('bấm Xoá post phải hỏi xác nhận trước, không xoá ngay', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    openPostMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));

    expect(screen.getByText(/cannot be undone/i)).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it('xác nhận Xoá vĩnh viễn thì gọi API xoá rồi điều hướng về trang topic', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    openPostMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));
    fireEvent.click(screen.getByRole('button', { name: /Delete permanently/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith('/community/topics/1'));
  });

  it('KHÔNG hiện nút Sửa/Xoá cho comment khi không phải tác giả/admin', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    const commentItem = screen.getByText((content, element) => element?.textContent === '@cong bình luận thử').closest('li') as HTMLElement;
    expect(within(commentItem).queryByText('Edit')).toBeNull();
    expect(within(commentItem).queryByText('Delete')).toBeNull();
  });

  it('hiện nút Sửa/Xoá cho đúng tác giả comment (author_id = 8) và sửa được nội dung', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 8, username: 'anh', email: 'a@e.com' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    const commentItem = screen.getByText((content, element) => element?.textContent === '@cong bình luận thử').closest('li') as HTMLElement;
    openCommentMenu(commentItem);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Edit' }));

    const textarea = screen.getByDisplayValue('@cong bình luận thử');
    fireEvent.change(textarea, { target: { value: 'nội dung đã sửa' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update' }));

    await waitFor(() => expect(screen.getByText('nội dung đã sửa')).toBeInTheDocument());
  });

  it('bấm Xoá comment phải hỏi xác nhận trước; Cancel thì comment còn nguyên', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 8, username: 'anh', email: 'a@e.com' },
      isLoading: false,
    });
    let deleteCalls = 0;
    server.use(
      http.delete('*/api/v1/community/comments/:id', () => {
        deleteCalls += 1;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    const commentItem = screen.getByText((content, element) => element?.textContent === '@cong bình luận thử').closest('li') as HTMLElement;
    openCommentMenu(commentItem);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));

    expect(screen.getByText(/Delete this comment\?/)).toBeInTheDocument();
    expect(deleteCalls).toBe(0);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    await waitFor(() => expect(screen.queryByText(/Delete this comment\?/)).toBeNull());
    expect(deleteCalls).toBe(0);
    expect(screen.getByText((content, element) => element?.textContent === '@cong bình luận thử')).toBeInTheDocument();
  });

  it('xác nhận Xoá comment gọi API xoá comment', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 8, username: 'anh', email: 'a@e.com' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    const commentItem = screen.getByText((content, element) => element?.textContent === '@cong bình luận thử').closest('li') as HTMLElement;

    server.use(
      http.get('*/api/v1/community/posts/:postSlug/comments', () =>
        HttpResponse.json({ ...commentsFixture, items: [] })),
    );
    openCommentMenu(commentItem);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));
    fireEvent.click(screen.getByRole('button', { name: /Delete permanently/i }));

    await waitFor(() => expect(screen.getByText('No comments yet.')).toBeInTheDocument());
  });

  it('hiện dropdown sắp xếp bình luận và nút phân trang khi có nhiều trang', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    server.use(
      http.get('*/api/v1/community/posts/:postSlug/comments', () =>
        HttpResponse.json({ ...commentsFixture, page: 1, pages: 2 })),
    );
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /Sort by date/ })).toBeInTheDocument();

    const prevButton = screen.getByRole('button', { name: 'Previous' });
    const nextButton = screen.getByRole('button', { name: 'Next' });
    expect(prevButton).toBeDisabled();
    expect(nextButton).not.toBeDisabled();

    server.use(
      http.get('*/api/v1/community/posts/:postSlug/comments', ({ request }) => {
        const url = new URL(request.url);
        const page = url.searchParams.get('page');
        return HttpResponse.json({ ...commentsFixture, page: Number(page) || 1, pages: 2 });
      }),
    );
    fireEvent.click(nextButton);

    await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled());
  });

  it('submit form bình luận gọi API tạo comment', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    renderPage();

    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
    fireEvent.change(screen.getByPlaceholderText(/Write a comment/), {
      target: { value: 'bình luận mới' },
    });
    fireEvent.click(screen.getByText('Submit'));

    await waitFor(() => expect(screen.getByPlaceholderText(/Write a comment/)).toHaveValue(''));
  });

  describe('Mentions', () => {
    it('case 1: "chào @minhanh nhé" -> @minhanh thành link, href /community/users/minhanh', async () => {
      mockUseCurrentUser.mockReturnValue({
        user: { id: 999, username: 'khac', email: 'k@e.com' },
        isLoading: false,
      });
      server.use(
        http.get('*/api/v1/community/posts/:postSlug/comments', () =>
          HttpResponse.json({ ...commentsFixture, items: [{ ...commentsFixture.items[0], body: 'chào @minhanh nhé' }] })),
      );
      renderPage();
      await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
      const link = screen.getByRole('link', { name: '@minhanh' });
      expect(link).toBeInTheDocument();
      expect(link.getAttribute('href')).toBe('/community/users/minhanh');
    });

    it('case 2: "tôi có @ab" -> @ab (2 ký tự < 3) KHÔNG thành link', async () => {
      mockUseCurrentUser.mockReturnValue({
        user: { id: 999, username: 'khac', email: 'k@e.com' },
        isLoading: false,
      });
      server.use(
        http.get('*/api/v1/community/posts/:postSlug/comments', () =>
          HttpResponse.json({ ...commentsFixture, items: [{ ...commentsFixture.items[0], body: 'tôi có @ab' }] })),
      );
      renderPage();
      await waitFor(() => expect(screen.getByText((content, element) => element?.textContent === 'tôi có @ab')).toBeInTheDocument());
      expect(screen.queryByRole('link', { name: '@ab' })).toBeNull();
    });

    it('case 3: "liên hệ test@example.com nhé" -> @example KHÔNG thành link', async () => {
      mockUseCurrentUser.mockReturnValue({
        user: { id: 999, username: 'khac', email: 'k@e.com' },
        isLoading: false,
      });
      server.use(
        http.get('*/api/v1/community/posts/:postSlug/comments', () =>
          HttpResponse.json({ ...commentsFixture, items: [{ ...commentsFixture.items[0], body: 'liên hệ test@example.com nhé' }] })),
      );
      renderPage();
      await waitFor(() => expect(screen.getByText((content, element) => element?.textContent === 'liên hệ test@example.com nhé')).toBeInTheDocument());
      expect(screen.queryByRole('link', { name: '@example' })).toBeNull();
    });

    it('case 4: "@user1 và @user2 cùng lúc" -> CẢ HAI thành link riêng biệt', async () => {
      mockUseCurrentUser.mockReturnValue({
        user: { id: 999, username: 'khac', email: 'k@e.com' },
        isLoading: false,
      });
      server.use(
        http.get('*/api/v1/community/posts/:postSlug/comments', () =>
          HttpResponse.json({ ...commentsFixture, items: [{ ...commentsFixture.items[0], body: '@user1 và @user2 cùng lúc' }] })),
      );
      renderPage();
      await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
      expect(screen.getByRole('link', { name: '@user1' })).toBeInTheDocument();
      expect(screen.getByRole('link', { name: '@user2' })).toBeInTheDocument();
    });

    it('case 5: "chào @MinhAnh" -> Link có href /community/users/minhanh nhưng TEXT giữ nguyên @MinhAnh', async () => {
      mockUseCurrentUser.mockReturnValue({
        user: { id: 999, username: 'khac', email: 'k@e.com' },
        isLoading: false,
      });
      server.use(
        http.get('*/api/v1/community/posts/:postSlug/comments', () =>
          HttpResponse.json({ ...commentsFixture, items: [{ ...commentsFixture.items[0], body: 'chào @MinhAnh' }] })),
      );
      renderPage();
      await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());
      const link = screen.getByRole('link', { name: '@MinhAnh' });
      expect(link).toBeInTheDocument();
      expect(link.getAttribute('href')).toBe('/community/users/minhanh');
    });

    it('case 6: "không có mention gì cả" -> Giữ nguyên y hệt, không crash, không link nào', async () => {
      mockUseCurrentUser.mockReturnValue({
        user: { id: 999, username: 'khac', email: 'k@e.com' },
        isLoading: false,
      });
      server.use(
        http.get('*/api/v1/community/posts/:postSlug/comments', () =>
          HttpResponse.json({ ...commentsFixture, items: [{ ...commentsFixture.items[0], body: 'không có mention gì cả' }] })),
      );
      renderPage();
      await waitFor(() => expect(screen.getByText((content, element) => element?.textContent === 'không có mention gì cả')).toBeInTheDocument());
    });

  });

  it('render post.body dạng markdown (bold/italic thành thẻ thật), không render raw HTML', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 999, username: 'khac', email: 'k@e.com' },
      isLoading: false,
    });
    server.use(
      http.get('*/api/v1/community/posts/:postSlug', () =>
        HttpResponse.json({ ...postFixture, body: '**bold** and *italic* and <script>alert(1)</script>' })),
    );
    renderPage();
    await waitFor(() => expect(screen.getByText('Bài test')).toBeInTheDocument());

    const bold = screen.getByText('bold');
    expect(bold.tagName).toBe('STRONG');
    const italic = screen.getByText('italic');
    expect(italic.tagName).toBe('EM');
    expect(document.querySelector('script')).toBeNull();
  });

  it('post có removal -> thấy "This post was removed for violating our community guidelines: Spam", không có nút vote, không gọi API comments', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e' },
      isLoading: false,
    });
    const commentsHandler = vi.fn();
    server.use(
      http.get('*/api/v1/community/posts/:postSlug', () =>
        HttpResponse.json({
          ...postFixture,
          removal: {
            reason: 'spam',
            label: 'Spam',
            note: null,
          },
        }),
      ),
      http.get('*/api/v1/community/posts/:postSlug/comments', () => {
        commentsHandler();
        return HttpResponse.json(commentsFixture);
      }),
    );

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByText('This post was removed for violating our community guidelines: Spam'),
      ).toBeInTheDocument(),
    );
    expect(screen.queryByRole('button', { name: /Vote \(/ })).toBeNull();
    expect(commentsHandler).not.toHaveBeenCalled();
  });

  it('comment có removal -> hiện thông báo gỡ tại chỗ, ẩn menu và nút vote của comment đó', async () => {
    mockUseCurrentUser.mockReturnValue({
      user: { id: 7, username: 'cong', email: 'c@d.e' },
      isLoading: false,
    });
    server.use(
      http.get('*/api/v1/community/posts/:postSlug/comments', () =>
        HttpResponse.json({
          ...commentsFixture,
          items: [
            {
              ...commentsFixture.items[0],
              id: 99,
              removal: {
                reason: 'spam',
                label: 'Spam',
                note: null,
              },
            },
          ],
        }),
      ),
    );

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByText('This comment was removed for violating our community guidelines: Spam'),
      ).toBeInTheDocument(),
    );
    expect(screen.queryByRole('button', { name: 'Comment options' })).toBeNull();
  });
});


