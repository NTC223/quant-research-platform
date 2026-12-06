import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

const push = vi.fn();
const mockSearchParams = vi.fn(() => new URLSearchParams());
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => mockSearchParams(),
}));

afterEach(() => {
  mockSearchParams.mockReturnValue(new URLSearchParams());
});

vi.mock('@/app/community/rich-text-editor', () => ({
  RichTextEditor: ({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder?: string }) => (
    <textarea placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
  ),
}));

import NewPostPage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <NewPostPage />
    </QueryClientProvider>,
  );
}

function getTextarea() {
  return screen.getByPlaceholderText('Share the details...') as HTMLTextAreaElement;
}

describe('trang /community/posts/new', () => {
  it('dropdown Topic liệt kê đúng các topic đã seed', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByLabelText('Topic')).toBeInTheDocument());
    const select = screen.getByLabelText('Topic') as HTMLSelectElement;
    const optionLabels = Array.from(select.options).map((o) => o.text);
    expect(optionLabels).toEqual(['Select a topic', 'General Discussion', 'Vietnam Users Forum']);
  });

  it('submit gọi đúng path {id}-{slug} và chuyển hướng tới post vừa tạo', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByLabelText('Topic')).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Bài mới' } });
    fireEvent.change(getTextarea(), { target: { value: 'Nội dung' } });
    fireEvent.change(screen.getByLabelText('Topic'), { target: { value: 'general-discussion' } });
    fireEvent.click(screen.getByRole('button', { name: 'Submit' }));
    await waitFor(() => expect(push).toHaveBeenCalledWith('/community/posts/10-bai-test'));
  });

  it('topic được chọn sẵn nếu URL có query param ?topic=', async () => {
    mockSearchParams.mockReturnValue(new URLSearchParams('topic=general-discussion'));
    renderPage();
    await waitFor(() => expect(screen.getByLabelText('Topic')).toBeInTheDocument());
    const select = screen.getByLabelText('Topic') as HTMLSelectElement;
    expect(select.value).toBe('general-discussion');
  });
});
