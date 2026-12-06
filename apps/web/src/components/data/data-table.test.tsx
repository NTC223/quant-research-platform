import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ApiError } from '@/lib/api/errors';

import { DataTable, type Column } from './data-table';

type Row = { id: number; name: string; sharpe: number | null };

const columns: Column<Row>[] = [
  { key: 'name', header: 'Tên', cell: (r) => r.name },
  { key: 'sharpe', header: 'Sharpe', cell: (r) => r.sharpe ?? '—' },
];

const rows: Row[] = [
  { id: 1, name: 'alpha một', sharpe: 1.2 },
  { id: 2, name: 'alpha hai', sharpe: null },
];

describe('DataTable', () => {
  it('vẽ tiêu đề cột và từng hàng', () => {
    render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} />);
    expect(screen.getByText('Tên')).toBeInTheDocument();
    expect(screen.getByText('alpha một')).toBeInTheDocument();
    expect(screen.getByText('alpha hai')).toBeInTheDocument();
  });

  it('ưu tiên lỗi hơn dữ liệu cũ -- không được vừa hiện bảng vừa nuốt lỗi', () => {
    render(
      <DataTable
        columns={columns}
        rows={rows}
        rowKey={(r) => r.id}
        error={new ApiError(500, 'máy chủ hỏng')}
      />
    );
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.queryByText('alpha một')).toBeNull();
  });

  it('hiện khung xương đúng số cột khi đang tải', () => {
    const { container } = render(
      <DataTable columns={columns} rows={undefined} rowKey={(r) => r.id} isLoading />
    );
    expect(container.querySelectorAll('tbody td')).toHaveLength(10);
  });

  it('hiện trạng thái rỗng khi mảng rỗng, không hiện bảng trống trơn', () => {
    render(
      <DataTable
        columns={columns}
        rows={[]}
        rowKey={(r) => r.id}
        emptyTitle="Chưa có gì"
      />
    );
    expect(screen.getByText('Chưa có gì')).toBeInTheDocument();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('đang tải lại mà đã có dữ liệu thì giữ dữ liệu, không nháy khung xương', () => {
    render(
      <DataTable columns={columns} rows={rows} rowKey={(r) => r.id} isLoading />
    );
    expect(screen.getByText('alpha một')).toBeInTheDocument();
  });
});
