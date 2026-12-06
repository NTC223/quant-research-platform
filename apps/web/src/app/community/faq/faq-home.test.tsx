import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

const { pushMock } = vi.hoisted(() => ({ pushMock: vi.fn() }));

vi.mock('next/navigation', async () => {
  const actual = await vi.importActual('next/navigation');
  return { ...actual, useRouter: () => ({ push: pushMock }) };
});

import { makeQueryClient } from '@/lib/query-client';

import FaqHomePage from './page';

function renderPage() {
  const client = makeQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <FaqHomePage />
    </QueryClientProvider>,
  );
}

describe('trang /community/faq', () => {
  it('vẽ category card từ API, link đúng {id}-{slug}', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('WQ Challenge Country')).toBeInTheDocument());
    const link = screen.getByText('WQ Challenge Country').closest('a');
    expect(link).toHaveAttribute('href', '/community/faq/categories/1-wq-challenge-country');
  });

  it('vẽ promoted article, link đúng tới trang article kèm category', async () => {
    renderPage();
    await waitFor(() =>
      expect(screen.getByText('What is Challenge-Country Leaderboard?')).toBeInTheDocument(),
    );
    const link = screen.getByText('What is Challenge-Country Leaderboard?').closest('a');
    expect(link).toHaveAttribute('href', '/community/faq/articles/10-what-is-challenge-country-leaderboard');
  });

  it('vẽ Recent activity từ feed toàn site, kèm author_username', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('Bai test site activity')).toBeInTheDocument());
    expect(screen.getByText(/Comment added/)).toBeInTheDocument();
    expect(screen.getByText('3')).toBeInTheDocument();
  });

  it('vẽ đủ 7 category card theo đúng thứ tự', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('Glossary')).toBeInTheDocument());
    const cards = screen.getAllByRole('link').filter((a) => a.getAttribute('href')?.includes('/categories/'));
    expect(cards.map((a) => a.textContent)).toEqual([
      expect.stringContaining('WQ Challenge Country'),
      expect.stringContaining('IQC 2026'),
      expect.stringContaining('General FAQs'),
      expect.stringContaining('Research FAQs'),
      expect.stringContaining('Getting Started for Users'),
      expect.stringContaining('Process to become a BRAIN consultant'),
      expect.stringContaining('Glossary'),
    ]);
  });

  it('gõ vào ô search hiện overlay với type counts + kết quả, Enter điều hướng sang trang search', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('WQ Challenge Country')).toBeInTheDocument());

    const input = screen.getByPlaceholderText('Search topics, concepts, questions');
    fireEvent.change(input, { target: { value: 'hello' } });

    await waitFor(() => expect(screen.getByText(/All types/)).toBeInTheDocument());
    expect(screen.getByText((_, el) => el?.textContent === "Hello, I'm stuck")).toBeInTheDocument();

    fireEvent.keyDown(input, { key: 'Enter' });
    expect(pushMock).toHaveBeenCalledWith('/community/faq/search?q=hello');
  });

  it('không gọi search khi input chỉ có khoảng trắng', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('WQ Challenge Country')).toBeInTheDocument());

    const input = screen.getByPlaceholderText('Search topics, concepts, questions');
    fireEvent.change(input, { target: { value: '   ' } });

    await new Promise((r) => setTimeout(r, 400));
    expect(screen.queryByText(/All types/)).not.toBeInTheDocument();
  });
});
