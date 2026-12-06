import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render as rtlRender, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

const push = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }), usePathname: () => '/learn' }));

import { makeQueryClient } from '@/lib/query-client';

import { LearnContent } from './learn-content';

const render = (ui: React.ReactElement) =>
  rtlRender(<QueryClientProvider client={makeQueryClient()}>{ui}</QueryClientProvider>);

describe('Learn: sidebar và ô tìm kiếm', () => {
  it('sidebar chỉ có Operators và FAQ, FAQ trỏ trang nội bộ', () => {
    render(<LearnContent />);
    expect(screen.getByRole('link', { name: 'Operators' })).toHaveAttribute('href', '/learn/operators');
    expect(screen.getByRole('link', { name: 'FAQ' })).toHaveAttribute('href', '/community/faq');
    for (const gone of ['Courses', 'Documentation', 'Events', 'Glossary']) {
      expect(screen.queryByRole('link', { name: gone })).not.toBeInTheDocument();
    }
  });

  it('gợi ý ô tìm kiếm khớp nội dung thực tế (operators, FAQ)', () => {
    render(<LearnContent />);
    expect(screen.getByPlaceholderText('Search operators, FAQ')).toBeInTheDocument();
  });

  it('gõ từ khoá thì hiện tối đa 3 operator và 3 FAQ ngay dưới ô Search, không che ô nhập', async () => {
    render(<LearnContent />);
    const input = screen.getByPlaceholderText('Search operators, FAQ');
    fireEvent.change(input, { target: { value: 'ts' } });
    const results = screen.getByTestId('learn-search-results');
    const opLinks = results.querySelectorAll('a[href^="/learn/operators?q="]');
    expect(opLinks.length).toBe(3);
    await waitFor(() => {
      expect(results.querySelector('a[href^="/community/faq/articles/"]')).not.toBeNull();
    });
    expect(results.querySelector('a[href^="/community/faq/search?q=ts"]')).not.toBeNull();
    expect(results.style.position).toBe('absolute');
    expect(results.style.top).toBe('100%');
  });

  it('Enter: có operator khớp thì sang operators, không khớp thì sang tìm FAQ', () => {
    push.mockClear();
    render(<LearnContent />);
    const input = screen.getByPlaceholderText('Search operators, FAQ');
    fireEvent.change(input, { target: { value: 'ts_mean' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(push).toHaveBeenLastCalledWith('/learn/operators?q=ts_mean');

    fireEvent.change(input, { target: { value: 'khong co operator nay' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(push).toHaveBeenLastCalledWith('/community/faq/search?q=khong%20co%20operator%20nay');
  });
});
