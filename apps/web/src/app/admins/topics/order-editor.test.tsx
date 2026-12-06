import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import { TopicOrderEditor } from './order-editor';

const topic = (id: number, name: string, sort_order: number) => ({
  id,
  name,
  slug: name.toLowerCase(),
  description: null,
  sort_order,
  post_count: 0,
  created_at: '2026-11-01T00:00:00Z',
  updated_at: '2026-11-01T00:00:00Z',
});

describe('TopicOrderEditor', () => {
  it('hiện số thứ tự 1..n, chưa có thay đổi thì Save/Reset bị khoá, Cancel đóng mà không lưu', () => {
    const onClose = vi.fn();
    render(
      <QueryClientProvider client={makeQueryClient()}>
        <TopicOrderEditor topics={[topic(1, 'Alpha', 10), topic(2, 'Beta', 20)]} onClose={onClose} />
      </QueryClientProvider>,
    );
    expect(screen.getByText('Alpha')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save order' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Reset' })).toBeDisabled();
    expect(screen.getByText('No changes yet.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onClose).toHaveBeenCalledOnce();
  });
});
