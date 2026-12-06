import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { Pagination } from './pagination';

describe('Pagination', () => {
  it('hiện trang hiện tại, tổng số trang và tổng số bản ghi', () => {
    render(<Pagination page={2} pages={5} total={97} onPageChange={() => {}} />);
    expect(screen.getByText(/2/)).toBeInTheDocument();
    expect(screen.getByText(/5/)).toBeInTheDocument();
    expect(screen.getByText(/97/)).toBeInTheDocument();
  });

  it('khoá nút Trước ở trang đầu', () => {
    render(<Pagination page={1} pages={3} total={30} onPageChange={() => {}} />);
    expect(screen.getByRole('button', { name: /trước/i })).toBeDisabled();
  });

  it('khoá nút Sau ở trang cuối', () => {
    render(<Pagination page={3} pages={3} total={30} onPageChange={() => {}} />);
    expect(screen.getByRole('button', { name: /sau/i })).toBeDisabled();
  });

  it('gọi onPageChange với số trang mới', () => {
    const onPageChange = vi.fn();
    render(<Pagination page={2} pages={5} total={50} onPageChange={onPageChange} />);
    screen.getByRole('button', { name: /sau/i }).click();
    expect(onPageChange).toHaveBeenCalledWith(3);
    screen.getByRole('button', { name: /trước/i }).click();
    expect(onPageChange).toHaveBeenCalledWith(1);
  });

  it('không hiện gì khi chỉ có một trang', () => {
    const { container } = render(
      <Pagination page={1} pages={1} total={4} onPageChange={() => {}} />
    );
    expect(container).toBeEmptyDOMElement();
  });
});
