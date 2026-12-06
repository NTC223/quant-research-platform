import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ResultPanel } from './result-panel';

const ketQua = {
  simulation_id: 1, sharpe: 1.82, returns: 0.0278, max_drawdown: -0.0832,
  equity_curve: { dates: ['2020-01-01'], values: [100] },
} as never;

describe('ResultPanel — bốn trạng thái phải phân biệt được', () => {
  it('rỗng: hiện câu mời, KHÔNG hiện biểu đồ lẫn tiến độ', () => {
    render(<ResultPanel trangThai="rong" tienDo={0} onHuy={vi.fn()} />);
    expect(screen.getByText('Simulate an alpha to view the results here.')).toBeInTheDocument();
    expect(screen.queryByTestId('pnl-chart')).not.toBeInTheDocument();
    expect(screen.queryByTestId('sim-progress')).not.toBeInTheDocument();
    expect(screen.getByTestId('sim-empty')).toHaveClass('simulation__results');
    expect(document.querySelector('.simulation__progress .simulation__cancel')).toBeInTheDocument();
  });

  it('đang chạy: hiện phần trăm và link huỷ, KHÔNG hiện biểu đồ lẫn câu mời', () => {
    render(<ResultPanel trangThai="dang-chay" tienDo={35} onHuy={vi.fn()} />);
    expect(screen.getByTestId('sim-progress')).toHaveTextContent('35%');
    expect(screen.getByText(/Simulations usually take a few minutes or more/)).toBeInTheDocument();
    expect(screen.queryByTestId('pnl-chart')).not.toBeInTheDocument();
    expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
  });

  it('xong: hiện biểu đồ, KHÔNG hiện tiến độ lẫn câu mời', async () => {
    render(<ResultPanel trangThai="xong" tienDo={100} ketQua={ketQua} onHuy={vi.fn()} />);
    await waitFor(() => expect(screen.getByTestId('pnl-chart')).toBeInTheDocument());
    expect(screen.queryByTestId('sim-progress')).not.toBeInTheDocument();
    expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
  });

  it('lỗi: hiện lỗi, và TUYỆT ĐỐI không hiện câu mời của trạng thái rỗng', () => {
    render(<ResultPanel trangThai="loi" tienDo={0} loi="rank: unknown field 'xyz'" onHuy={vi.fn()} />);
    const err = screen.getByTestId('sim-error');
    expect(err).toHaveTextContent("rank: unknown field 'xyz'");
    expect(err).toHaveClass('alphas__message');
    expect(err).toHaveClass('alphas__message--error');
    expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
    expect(screen.queryByTestId('pnl-chart')).not.toBeInTheDocument();
  });

  it('lỗi TẢI (không phải run hỏng) cũng ra trạng thái lỗi, không phải rỗng', () => {
    render(<ResultPanel trangThai="loi" tienDo={0} loi="Failed to fetch" onHuy={vi.fn()} />);
    expect(screen.getByTestId('sim-error')).toHaveTextContent('Failed to fetch');
    expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
  });

  it('xong nhưng chưa có kết quả: hiện tiến độ, KHÔNG nổ và KHÔNG rơi về rỗng', () => {
    render(<ResultPanel trangThai="xong" tienDo={100} ketQua={null} onHuy={vi.fn()} />);
    expect(screen.getByTestId('sim-progress')).toBeInTheDocument();
    expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
    expect(screen.queryByTestId('pnl-chart')).not.toBeInTheDocument();
  });

  it('bấm huỷ lúc đang chạy thì gọi onHuy', () => {
    const onHuy = vi.fn();
    render(<ResultPanel trangThai="dang-chay" tienDo={10} onHuy={onHuy} />);
    const nut = screen.getByTestId('sim-cancel');
    expect(nut).toBeInTheDocument();
    fireEvent.click(nut);
    expect(onHuy).toHaveBeenCalledOnce();
  });

  it('trạng thái đang chạy dùng đúng class DOM thật simulation__progress', () => {
    const onHuy = vi.fn();
    render(<ResultPanel trangThai="dang-chay" tienDo={35} ketQua={null} onHuy={onHuy} />);
    expect(document.querySelector('.simulation__results .simulation__progress')).toBeInTheDocument();
    expect(document.querySelector('.ui.progress.simulation__bar')).toHaveAttribute('data-percent', '35');
    expect(screen.getByText('35%')).toBeInTheDocument();
    expect(screen.getByText('TIP')).toBeInTheDocument();

    const cancelTarget = screen.getByTestId('sim-cancel');
    fireEvent.click(cancelTarget);
    expect(onHuy).toHaveBeenCalledOnce();
  });
});

