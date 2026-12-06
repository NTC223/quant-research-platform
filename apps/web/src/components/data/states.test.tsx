import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { ApiError } from '@/lib/api/errors';

import { EmptyState } from './empty-state';
import { ErrorState } from './error-state';
import { TableSkeleton } from './table-skeleton';

function renderInTable(ui: ReactNode) {
  return render(
    <table>
      <tbody>{ui}</tbody>
    </table>
  );
}

describe('EmptyState', () => {
  it('hiện tiêu đề và mô tả', () => {
    render(<EmptyState title="Chưa có alpha nào" description="Tạo alpha đầu tiên" />);
    expect(screen.getByText('Chưa có alpha nào')).toBeInTheDocument();
    expect(screen.getByText('Tạo alpha đầu tiên')).toBeInTheDocument();
  });
});

describe('ErrorState', () => {
  it('hiện detail của ApiError chứ không hiện thông điệp chung chung', () => {
    render(<ErrorState error={new ApiError(403, 'Không có quyền')} />);
    expect(screen.getByText(/Không có quyền/)).toBeInTheDocument();
  });

  it('nói rõ khi 401 rằng phiên đã hết hạn', () => {
    render(<ErrorState error={new ApiError(401, 'Not authenticated')} />);
    expect(screen.getByText(/hết hạn|đăng nhập/i)).toBeInTheDocument();
  });

  it('vẫn hiện được với lỗi không phải ApiError', () => {
    render(<ErrorState error={new Error('mạng hỏng')} />);
    expect(screen.getByText(/mạng hỏng/)).toBeInTheDocument();
  });

  it('không vỡ khi error là giá trị lạ', () => {
    render(<ErrorState error={{ gì_đó: true }} />);
    expect(screen.getByRole('alert')).toBeInTheDocument();
  });

  it('gọi onRetry khi bấm thử lại', () => {
    const onRetry = vi.fn();
    render(<ErrorState error={new ApiError(500, 'lỗi máy chủ')} onRetry={onRetry} />);
    fireEvent.click(screen.getByRole('button', { name: /thử lại/i }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it('không cho thử lại khi 401 -- lần gọi sau vẫn 401', () => {
    render(<ErrorState error={new ApiError(401, 'Not authenticated')} onRetry={vi.fn()} />);
    expect(screen.queryByRole('button', { name: /thử lại/i })).toBeNull();
  });

  it('không hiện nút thử lại khi không truyền onRetry', () => {
    render(<ErrorState error={new ApiError(403, 'cấm')} />);
    expect(screen.queryByRole('button', { name: /thử lại/i })).toBeNull();
  });
});

describe('TableSkeleton', () => {
  it('dựng đúng số hàng và số cột được yêu cầu', () => {
    const { container } = renderInTable(<TableSkeleton rows={3} columns={4} />);
    expect(container.querySelectorAll('tr')).toHaveLength(3);
    expect(container.querySelectorAll('td')).toHaveLength(12);
  });

  it('mặc định 5 hàng', () => {
    const { container } = renderInTable(<TableSkeleton columns={2} />);
    expect(container.querySelectorAll('tr')).toHaveLength(5);
  });
});
