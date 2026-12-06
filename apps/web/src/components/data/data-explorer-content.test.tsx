import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

import { DataExplorerContent } from './data-explorer-content';

function renderPage() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <DataExplorerContent />
    </QueryClientProvider>,
  );
}

describe('DataExplorerContent', () => {
  it('hiện thẻ category với số field, bấm vào thì lọc bảng field theo category', async () => {
    renderPage();
    const card = await screen.findByTestId('data-category-Price Volume');
    expect(card).toHaveTextContent('Fields: 2');

    fireEvent.click(card);
    const table = await screen.findByTestId('fields-table');
    expect(within(table).getByText('close')).toBeInTheDocument();
    expect(within(table).getByText('volume')).toBeInTheDocument();
    expect(within(table).queryByText('assets')).not.toBeInTheDocument();
    expect(within(table).queryByText('Dataset')).not.toBeInTheDocument();
    expect(within(table).getByText('Unit')).toBeInTheDocument();
  });

  it('Browse all fields + ô search lọc theo tên/mô tả', async () => {
    renderPage();
    await screen.findByTestId('data-category-Fundamental');
    fireEvent.click(screen.getByText('Browse all fields'));
    const table = await screen.findByTestId('fields-table');
    await waitFor(() => expect(within(table).getByText('assets')).toBeInTheDocument());

    fireEvent.change(screen.getByTestId('fields-search'), { target: { value: 'closing' } });
    expect(within(table).getByText('close')).toBeInTheDocument();
    expect(within(table).queryByText('assets')).not.toBeInTheDocument();
  });

  it('Browse by category mở bảng Categories browser', async () => {
    renderPage();
    await screen.findByTestId('data-category-Fundamental');
    fireEvent.click(screen.getByText('Browse by category'));
    const modal = await screen.findByTestId('categories-modal');
    expect(within(modal).getByText('Fundamental')).toBeInTheDocument();
    expect(within(modal).getByText('Regions')).toBeInTheDocument();
  });

  it('gõ vào ô Search ở trang đầu rồi submit: sang bảng field đã lọc', async () => {
    renderPage();
    await screen.findByTestId('data-category-Fundamental');
    fireEvent.change(screen.getByPlaceholderText(/Search by field name/), { target: { value: 'volume' } });
    fireEvent.click(screen.getByTestId('data-search-button'));
    const table = await screen.findByTestId('fields-table');
    expect(within(table).getByText('volume')).toBeInTheDocument();
    expect(within(table).queryByText('close')).not.toBeInTheDocument();
    expect(screen.getByTestId('fields-search')).toHaveValue('volume');
  });

  it('Page size đổi số dòng mỗi trang, Next sang trang sau', async () => {
    renderPage();
    await screen.findByTestId('data-category-Fundamental');
    fireEvent.click(screen.getByText('Browse all fields'));
    const table = await screen.findByTestId('fields-table');
    const pager = screen.getByTestId('fields-pagination');
    expect(pager).toHaveTextContent('out of 3');
    fireEvent.change(screen.getByTestId('fields-page-size'), { target: { value: '1' } });
    expect(within(table).getByText('assets')).toBeInTheDocument();
    expect(within(table).queryByText('close')).not.toBeInTheDocument();
    fireEvent.click(within(pager).getByText('Next'));
    expect(within(table).getByText('close')).toBeInTheDocument();
  });

  it('ô Search ở trang đầu gợi ý field khi gõ, chọn gợi ý thì sang bảng field', async () => {
    renderPage();
    await screen.findByTestId('data-category-Fundamental');
    const input = screen.getByPlaceholderText(/Search by field name/);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: 'vol' } });
    const list = await screen.findByTestId('data-suggestions');
    expect(within(list).getByText('volume')).toBeInTheDocument();
    expect(within(list).queryByText('close')).not.toBeInTheDocument();
    fireEvent.mouseDown(within(list).getByText('volume'));
    const table = await screen.findByTestId('fields-table');
    expect(within(table).getByText('volume')).toBeInTheDocument();
    expect(screen.getByTestId('fields-search')).toHaveValue('volume');
  });
});
