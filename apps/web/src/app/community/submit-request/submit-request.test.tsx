import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, replace: vi.fn(), back: vi.fn() }) }));

const createRequest = vi.fn();
vi.mock('@/lib/api/requests-upload', () => ({
  createRequest: (...a: unknown[]) => createRequest(...a),
  addRequestComment: vi.fn(),
}));

import SubmitRequestPage from './page';

function renderPage() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <SubmitRequestPage />
    </QueryClientProvider>,
  );
}

const file = (name: string) => new File([new Uint8Array(3)], name, { type: 'image/png' });

function fillForm() {
  fireEvent.change(screen.getByLabelText(/What do you need help with/), { target: { value: 'bug' } });
  fireEvent.change(screen.getByLabelText(/Category/), { target: { value: 'IQC' } });
  fireEvent.change(screen.getByLabelText(/Subject/), { target: { value: 'Loi dang nhap' } });
  fireEvent.change(screen.getByLabelText(/Description/), { target: { value: 'khong vao duoc' } });
}

beforeEach(() => {
  push.mockReset();
  createRequest.mockReset();
});

describe('trang /community/submit-request', () => {
  it('giá trị select là giá trị API (help type) và 12 category', () => {
    renderPage();
    const help = screen.getByLabelText(/What do you need help with/) as HTMLSelectElement;
    expect([...help.options].map((o) => o.value)).toEqual(['', 'question', 'bug', 'feature']);
    const cat = screen.getByLabelText(/Category/) as HTMLSelectElement;
    expect(cat.options.length).toBe(13);
  });

  it('gửi đúng giá trị + file rồi chuyển tới trang chi tiết', async () => {
    createRequest.mockResolvedValue({ id: 99 });
    renderPage();
    fillForm();
    const f = file('a.png');
    fireEvent.change(screen.getByLabelText('Attach files'), { target: { files: [f] } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    await waitFor(() => expect(createRequest).toHaveBeenCalledWith(
      { help_type: 'bug', category: 'IQC', subject: 'Loi dang nhap', description: 'khong vao duoc' }, [f],
    ));
    await waitFor(() => expect(push).toHaveBeenCalledWith('/community/requests/99'));
  });

  it('bấm đúp chỉ gửi một request; nút khóa khi đang gửi', async () => {
    createRequest.mockReturnValue(new Promise(() => {}));
    renderPage();
    fillForm();
    const submit = screen.getByRole('button', { name: 'Submit' });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(submit).toBeDisabled());
    expect(createRequest).toHaveBeenCalledTimes(1);
  });

  it('sau khi gửi thành công nút vẫn khóa trong lúc chuyển trang: bấm lại không tạo request thứ hai', async () => {
    createRequest.mockResolvedValue({ id: 99 });
    renderPage();
    fillForm();
    const submit = screen.getByRole('button', { name: 'Submit' });
    fireEvent.click(submit);
    await waitFor(() => expect(push).toHaveBeenCalledWith('/community/requests/99'));
    expect(submit).toBeDisabled();
    fireEvent.click(submit);
    expect(createRequest).toHaveBeenCalledTimes(1);
  });

  it('lỗi từ server hiện alert, nút mở lại, không chuyển trang', async () => {
    createRequest.mockRejectedValue(new Error('File type not allowed: .exe'));
    renderPage();
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('File type not allowed: .exe');
    expect(screen.getByRole('button', { name: 'Submit' })).toBeEnabled();
    expect(push).not.toHaveBeenCalled();
  });

  it('file không hợp lệ bị chặn ở client (không gọi API)', async () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('Attach files'), { target: { files: [file('x.exe')] } });
    expect(await screen.findByRole('alert')).toHaveTextContent('x.exe: file type not allowed');
    expect(createRequest).not.toHaveBeenCalled();
  });

  it('kéo-thả file vào vùng Add file', async () => {
    renderPage();
    fireEvent.drop(screen.getByRole('button', { name: /Add file or drop files here/ }), {
      dataTransfer: { files: [file('dropped.png')] },
    });
    expect(await screen.findByText('dropped.png')).toBeInTheDocument();
  });
});
