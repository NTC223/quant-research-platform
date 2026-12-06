import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { AlphaPaginationFooter, buildPageItems } from './alpha-pagination-footer';

describe('buildPageItems — dãy số trang + dấu "..."', () => {
  it('trang 1/7 (mẫu DOM thật đo được): [1, 2, dots, 7]', () => {
    expect(buildPageItems(1, 7)).toEqual([1, 2, 'dots', 7]);
  });

  it('chỉ 1 trang: [1], không có dots', () => {
    expect(buildPageItems(1, 1)).toEqual([1]);
  });

  it('trang giữa (4/7): giữ cửa sổ quanh trang hiện tại + đầu/cuối', () => {
    expect(buildPageItems(4, 7)).toEqual([1, 'dots', 3, 4, 5, 'dots', 7]);
  });
});

describe('AlphaPaginationFooter — khớp cây DOM thật (pagination-bottom)', () => {
  it('VẪN hiện khi chỉ có 1 trang -- DOM thật là khối chrome luôn có mặt của .ReactTable, không tự ẩn', () => {
    const { container } = render(
      <AlphaPaginationFooter page={1} pages={1} total={5} pageSize={20} onPageChange={() => {}} />,
    );
    expect(container.querySelector('.pagination-bottom')).not.toBeNull();
    const prev = screen.getByTestId('pagination-prev-button');
    const next = screen.getByTestId('pagination-next-button');
    expect(prev).toBeDisabled();
    expect(next).toBeDisabled();
  });

  it('trang 1/7: Prev disabled, Next active, đúng nhãn "out of 64"', () => {
    render(<AlphaPaginationFooter page={1} pages={7} total={64} pageSize={20} onPageChange={() => {}} />);

    expect(screen.getByText('out of')).toBeInTheDocument();
    expect(screen.getByText('64')).toBeInTheDocument();

    const prev = screen.getByTestId('pagination-prev-button');
    expect(prev).toBeDisabled();
    expect(prev).toHaveClass('pagination-footer__button--disabled');

    const next = screen.getByTestId('pagination-next-button');
    expect(next).not.toBeDisabled();
    expect(next).toHaveClass('pagination-footer__button--active');
  });

  it('bấm số trang thì gọi onPageChange đúng trang đó', () => {
    const onPageChange = vi.fn();
    render(<AlphaPaginationFooter page={1} pages={7} total={64} pageSize={20} onPageChange={onPageChange} />);

    fireEvent.click(screen.getByTestId('pagination-2-button'));
    expect(onPageChange).toHaveBeenCalledWith(2);
  });

  it('bấm Next/Prev thì đổi trang +-1', () => {
    const onPageChange = vi.fn();
    render(<AlphaPaginationFooter page={3} pages={7} total={64} pageSize={20} onPageChange={onPageChange} />);

    fireEvent.click(screen.getByTestId('pagination-next-button'));
    expect(onPageChange).toHaveBeenCalledWith(4);

    fireEvent.click(screen.getByTestId('pagination-prev-button'));
    expect(onPageChange).toHaveBeenCalledWith(2);
  });
});
