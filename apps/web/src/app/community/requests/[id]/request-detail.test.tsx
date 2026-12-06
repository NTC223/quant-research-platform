import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { adminMeModeratorFixture } from '@/test/msw/admins.handlers';
import { requestDetailFixture } from '@/test/msw/requests.handlers';
import { server } from '@/test/msw/server';

const mockUseCurrentUser = vi.fn();
vi.mock('@/lib/use-current-user', () => ({ useCurrentUser: () => mockUseCurrentUser() }));

const addRequestComment = vi.fn();
vi.mock('@/lib/api/requests-upload', () => ({
  addRequestComment: (...a: unknown[]) => addRequestComment(...a),
  createRequest: vi.fn(),
}));

import RequestDetailPage from './page';

const requester = { id: 7, username: 'anh', email: 'a@e.com', roles: ['researcher'] };
const staff = { id: 3, username: 'tt54788', email: 't@e.com', roles: ['staff'] };

function renderPage(id = '51443') {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <RequestDetailPage params={Promise.resolve({ id })} />
    </QueryClientProvider>,
  );
}

const file = (name: string, size = 3) => new File([new Uint8Array(size)], name, { type: 'image/png' });

beforeEach(() => {
  addRequestComment.mockReset();
  mockUseCurrentUser.mockReturnValue({ user: requester, isLoading: false });
});

describe('trang /community/requests/[id]', () => {
  it('breadcrumb, tiêu đề, thân bài (người yêu cầu, mô tả, file đính kèm với Download)', async () => {
    renderPage();
    expect(await screen.findByRole('heading', { name: requestDetailFixture.subject })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'My activities' })).toHaveAttribute('href', '/community/requests');
    const article = screen.getByTestId('request-body');
    expect(within(article).getByText('Pham Thi Minh Anh')).toBeInTheDocument();
    expect(within(article).getByText(/please check my alpha/)).toBeInTheDocument();
    expect(within(article).getByText('board.png')).toBeInTheDocument();
    expect(within(article).getByText('50 KB')).toBeInTheDocument();
    expect(within(article).getByRole('link', { name: 'Download' })).toHaveAttribute(
      'href', '/api/v1/requests/51443/attachments/1',
    );
  });

  it('trả lời của nhân viên hiện bên dưới, có huy hiệu Support staff', async () => {
    renderPage();
    const reply = (await screen.findByTestId('request-comment-5'));
    expect(within(reply).getByText('TT54788')).toBeInTheDocument();
    expect(within(reply).getByText(/thank you for the detailed report/)).toBeInTheDocument();
    expect(within(reply).getByLabelText('Support staff')).toBeInTheDocument();
  });

  it('thanh bên: Requester, Created, Last activity, Assigned to, Id, Status, Priority, loại nhu cầu, Category, Attachments', async () => {
    renderPage();
    await screen.findByRole('heading', { name: requestDetailFixture.subject });
    const side = screen.getByRole('complementary');
    const dd = (label: string) => within(side).getByText(label).nextElementSibling as HTMLElement;
    expect(dd('Requester')).toHaveTextContent('Pham Thi Minh Anh');
    expect(dd('Assigned to')).toHaveTextContent('tt54788');
    expect(dd('Id')).toHaveTextContent('#51443');
    expect(within(dd('Status')).getByText('solved')).toHaveAttribute('data-status', 'solved');
    expect(dd('Priority')).toHaveTextContent('—');
    expect(dd('What do you need help with?')).toHaveTextContent('I want to report a bug');
    expect(dd('Category')).toHaveTextContent('Alphas / Super alphas');
    expect(within(dd('Attachments')).getByText('board.png')).toBeInTheDocument();
    expect(within(side).getByText('Created')).toBeInTheDocument();
    expect(within(side).getByText('Last activity')).toBeInTheDocument();
  });

  it('request không tồn tại / không có quyền -> thông báo lỗi', async () => {
    renderPage('404');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  it('request đã solved vẫn cho trả lời', async () => {
    renderPage();
    await screen.findByRole('heading', { name: requestDetailFixture.subject });
    expect(screen.getByPlaceholderText('Add to conversation')).toBeInTheDocument();
  });
});

describe('ô Add to conversation', () => {
  async function open() {
    renderPage();
    await screen.findByRole('heading', { name: requestDetailFixture.subject });
    fireEvent.focus(screen.getByPlaceholderText('Add to conversation'));
    return await screen.findByRole('textbox', { name: 'Add to conversation' });
  }

  it('bung ra khi focus; Submit khóa tới khi có nội dung; gửi đúng đối số rồi xóa ô', async () => {
    addRequestComment.mockResolvedValue({});
    const box = await open();
    const submit = screen.getByRole('button', { name: 'Submit' });
    expect(submit).toBeDisabled();
    fireEvent.change(box, { target: { value: 'xin chao' } });
    expect(submit).toBeEnabled();
    fireEvent.click(submit);
    await waitFor(() => expect(addRequestComment).toHaveBeenCalledWith(51443, { body: 'xin chao', status: undefined }, []));
    await waitFor(() => expect((box as HTMLTextAreaElement).value).toBe(''));
  });

  it('chỉ gửi một lần khi bấm đúp (nút khóa khi đang gửi)', async () => {
    addRequestComment.mockReturnValue(new Promise(() => {}));
    const box = await open();
    fireEvent.change(box, { target: { value: 'x' } });
    const submit = screen.getByRole('button', { name: 'Submit' });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(submit).toBeDisabled());
    expect(addRequestComment).toHaveBeenCalledTimes(1);
  });

  it('thêm, hiện và bỏ file; gửi kèm file', async () => {
    addRequestComment.mockResolvedValue({});
    const box = await open();
    const a = file('a.png');
    fireEvent.change(screen.getByLabelText('Attach files'), { target: { files: [a] } });
    expect(screen.getByText('a.png')).toBeInTheDocument();
    fireEvent.change(box, { target: { value: 'co file' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    await waitFor(() => expect(addRequestComment).toHaveBeenCalledWith(51443, { body: 'co file', status: undefined }, [a]));

    fireEvent.change(screen.getByLabelText('Attach files'), { target: { files: [file('b.png')] } });
    fireEvent.click(screen.getByRole('button', { name: 'Remove b.png' }));
    expect(screen.queryByText('b.png')).toBeNull();
  });

  it('file không hợp lệ: hiện lỗi, không thêm', async () => {
    await open();
    fireEvent.change(screen.getByLabelText('Attach files'), { target: { files: [file('x.html')] } });
    expect(await screen.findByRole('alert')).toHaveTextContent('x.html: file type not allowed');
    expect(screen.queryByRole('button', { name: 'Remove x.html' })).toBeNull();
  });

  it('kéo-thả file vào vùng Add file', async () => {
    await open();
    const zone = screen.getByRole('button', { name: /Add file or drop files here/ });
    fireEvent.drop(zone, { dataTransfer: { files: [file('dropped.png')] } });
    expect(await screen.findByText('dropped.png')).toBeInTheDocument();
  });

  it('lỗi từ server hiện alert và giữ nội dung', async () => {
    addRequestComment.mockRejectedValue(new Error('Boom'));
    const box = await open();
    fireEvent.change(box, { target: { value: 'giu lai' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Boom');
    expect((box as HTMLTextAreaElement).value).toBe('giu lai');
  });

  it('user thường (403 /admins/me) KHÔNG thấy "Submit as"', async () => {
    mockUseCurrentUser.mockReturnValue({ user: requester, isLoading: false });
    await open();
    expect(screen.queryByLabelText('Submit as')).toBeNull();
  });

  it('nhân viên (msw /admins/me 200): mặc định Awaiting your reply, chọn Solved thì gửi status=solved', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeModeratorFixture)),
    );
    mockUseCurrentUser.mockReturnValue({ user: staff, isLoading: false });
    addRequestComment.mockResolvedValue({});
    const box = await open();
    await waitFor(() => expect(screen.getByLabelText('Submit as')).toBeInTheDocument());
    const select = screen.getByLabelText('Submit as') as HTMLSelectElement;
    expect(select.value).toBe('awaiting_reply');
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Open', 'Awaiting your reply', 'Solved',
    ]);
    fireEvent.change(select, { target: { value: 'solved' } });
    fireEvent.change(box, { target: { value: 'xong' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    await waitFor(() => expect(addRequestComment).toHaveBeenCalledWith(51443, { body: 'xong', status: 'solved' }, []));
  });

  it('staff trả lời request CỦA CHÍNH MÌNH thì không có "Submit as"', async () => {
    server.use(
      http.get('*/api/v1/admins/me', () => HttpResponse.json(adminMeModeratorFixture)),
    );
    mockUseCurrentUser.mockReturnValue({ user: { ...requester, roles: ['staff'] }, isLoading: false });
    await open();
    expect(screen.queryByLabelText('Submit as')).toBeNull();
  });
});
