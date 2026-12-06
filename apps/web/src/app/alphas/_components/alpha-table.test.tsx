import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';

import type { components } from '@/lib/api/schema';

import { AlphaTable } from './alpha-table';

type Alpha = components['schemas']['AlphaResponse'];

const baseAlpha: Alpha = {
  id: 1,
  name: 'alpha thử',
  description: null,
  owner_id: 7,
  code: {},
  raw_code: '-ts_rank(close, 20)',
  is_valid: true,
  status: 'active',
  tags: [],
  metrics: null,
  created_at: '2026-09-04T00:00:00Z',
  updated_at: '2026-09-05T00:00:00Z',
};

function renderTable(items: Alpha[], activeTab: 'unsubmitted' | 'submitted' = 'submitted') {
  return render(
    <AlphaTable
      items={items}
      isLoading={false}
      error={null}
      onRetry={() => {}}
      activeTab={activeTab}
      page={1}
      pages={1}
      total={items.length}
      pageSize={20}
      onPageChange={() => {}}
    />,
  );
}

describe('AlphaTable — khớp cây DOM thật (alphas-dom.html)', () => {
  it('tab submitted: có cột Status thật với pill class theo đúng trạng thái alpha', () => {
    renderTable([baseAlpha], 'submitted');

    expect(document.querySelector('.table__sort--status')).not.toBeNull();

    const pill = document.querySelector('.alphas-list-table__cell-content-status--active');
    expect(pill).not.toBeNull();
    expect(pill?.textContent).toBe('ACTIVE');
  });

  it('tab unsubmitted: KHÔNG có cột Status -- DOM thật trang chính (platform.worldquantbrain.com/alphas/unsubmitted) không có cột này', () => {
    renderTable([baseAlpha], 'unsubmitted');

    expect(document.querySelector('.table__sort--status')).toBeNull();
    expect(document.querySelector('.alphas-list-table__cell-content--status')).toBeNull();
  });

  it('chỉ có DUY NHẤT một cột ngày — không còn vừa Date Created vừa Date Submitted', () => {
    renderTable([baseAlpha]);

    const dateCreatedHeaders = document.querySelectorAll('.table__sort--dateCreated');
    const dateSubmittedHeaders = document.querySelectorAll('.table__sort--dateSubmitted');
    expect(dateCreatedHeaders.length + dateSubmittedHeaders.length).toBe(1);
  });

  it('tab submitted: cột ngày là "Date Submitted (EST)", lấy từ updated_at', () => {
    renderTable([baseAlpha], 'submitted');

    expect(screen.getByText('Date Submitted (EST)')).toBeInTheDocument();
    expect(document.querySelector('.table__sort--dateSubmitted')).not.toBeNull();
    expect(screen.getByText('2026-09-05')).toBeInTheDocument();
  });

  it('tab unsubmitted: cột ngày là "Date Created (EST)", lấy từ created_at', () => {
    renderTable([baseAlpha], 'unsubmitted');

    expect(screen.getByText('Date Created (EST)')).toBeInTheDocument();
    expect(document.querySelector('.table__sort--dateCreated')).not.toBeNull();
    expect(screen.getByText('2026-09-04')).toBeInTheDocument();
  });

  it('icon code-btn (Link) phải block-level -- <a> mặc định inline bỏ qua height:39px của CSS thật, icon biến mất', () => {
    renderTable([baseAlpha]);
    const codeBtn = document.querySelector('a.code-btn');
    expect(codeBtn).not.toBeNull();
    expect(codeBtn).toHaveClass('block');
  });

  it('filter cột Type là multi-select trigger (id="type"), không phải input text', () => {
    renderTable([baseAlpha]);

    const typeFilter = document.querySelector('#type.multi-select-filters__trigger');
    expect(typeFilter).not.toBeNull();
  });

  it('mặc định có cột Book Size (mới, khớp popup Select Columns thật, checked mặc định)', () => {
    const alphaWithBookSize: Alpha = { ...baseAlpha, metrics: { book_size: 20000000 } };
    renderTable([alphaWithBookSize]);

    expect(screen.getByText('Book Size')).toBeInTheDocument();
    expect(document.querySelector('.alphas-list-table__cell-content--bookSize')).not.toBeNull();
  });

  it('nhãn "Book Size" không xuống dòng, vỡ hàng header -- user báo 2026-09-14', () => {
    renderTable([baseAlpha]);

    const headerCell = document.querySelector('.table__sort--bookSize');
    expect(headerCell).toHaveStyle({ whiteSpace: 'nowrap' });
    const rtTh = headerCell?.closest('.rt-th') as HTMLElement;
    expect(parseInt(rtTh.style.width, 10)).toBeGreaterThanOrEqual(100);
  });

  it('popup Select Columns: bấm nút, bỏ tick ID, Apply -- cột ID biến mất khỏi bảng', () => {
    renderTable([baseAlpha]);
    expect(screen.getByText('ID')).toBeInTheDocument();

    fireEvent.click(screen.getByText('Select Columns'));
    fireEvent.click(screen.getAllByText('ID')[1].closest('.ui.checkbox, .ui.checked.checkbox')!);
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));

    expect(screen.queryByText('ID')).not.toBeInTheDocument();
    expect(document.querySelector('.alphas-list-table__cell-content--alphaId')).toBeNull();
  });
});
