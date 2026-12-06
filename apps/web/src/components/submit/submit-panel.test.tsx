import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { SubmitPanel } from './submit-panel';

const KET_QUA_DAY_DU = {
  decision: 'rejected',
  reason: 'correlated_with:12',
  stage: 2,
  os: { sharpe: 1.5, returns: 0.2, ref_backtest_info: 7 },
  correlation: { max: 0.9, against: 12, correlated: [12], skipped: false },
  settings_used: {},
  checks: [
    {
      stage: 1,
      name: 'POOL_CORRELATION_IS',
      status: 'pass' as const,
      value: 0.25,
      threshold: 0.70,
      detail: {},
    },
    {
      stage: 2,
      name: 'OS_SHARPE',
      status: 'pass' as const,
      value: 1.5,
      threshold: 0.5,
      detail: {},
    },
  ],
};

const trangThai = vi.hoisted(() => ({
  data: undefined as unknown,
  isLoading: false,
  isError: false,
  error: null as unknown,
  isPending: false,
  isSubmitError: false,
  submitError: null as unknown,
  mutate: vi.fn(),
}));

vi.mock('@/lib/api/queries/submission', () => ({
  useSubmission: () => ({
    data: trangThai.data,
    isLoading: trangThai.isLoading,
    isError: trangThai.isError,
    error: trangThai.error,
  }),
  useSubmitAlpha: () => ({
    mutate: trangThai.mutate,
    isPending: trangThai.isPending,
    isError: trangThai.isSubmitError,
    error: trangThai.submitError,
  }),
}));

describe('SubmitPanel — bốn trạng thái phải phân biệt được', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    trangThai.data = undefined;
    trangThai.isLoading = false;
    trangThai.isError = false;
    trangThai.error = null;
    trangThai.isPending = false;
    trangThai.isSubmitError = false;
    trangThai.submitError = null;
  });

  it('chưa từng nộp: có nút Submit, KHÔNG có bảng cổng lẫn dấu hiệu đang chạy', () => {
    trangThai.data = { status: 'simulated', validation_result: null };
    render(<SubmitPanel alphaId={7} />);

    expect(screen.getByTestId('submit-button')).toBeInTheDocument();
    expect(screen.getByTestId('submit-button')).toBeEnabled();

    expect(screen.queryByTestId('gate-table')).not.toBeInTheDocument();
    expect(screen.queryByTestId('submit-running')).not.toBeInTheDocument();
    expect(screen.queryByTestId('submit-decision')).not.toBeInTheDocument();
  });

  it('đã nộp: hiện thông báo chờ hệ thống, nút Submit bị khoá, chưa có bảng cổng, KHÔNG có spinner', () => {
    trangThai.data = { status: 'submitted', validation_result: null };
    render(<SubmitPanel alphaId={7} />);

    expect(screen.getByTestId('submit-running')).toBeInTheDocument();
    expect(screen.getByText('Đã nộp, chờ hệ thống xử lý')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Alpha đã được ghi nhận. Hệ thống sẽ chạy kiểm tra Out-of-Sample và tương quan với pool ở các bước sau.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId('submit-button')).toBeDisabled();
    expect(document.querySelector('.animate-spin')).not.toBeInTheDocument();

    expect(screen.queryByTestId('gate-table')).not.toBeInTheDocument();
    expect(screen.queryByTestId('submit-decision')).not.toBeInTheDocument();
  });

  it('đã có phán quyết: có bảng cổng và reason, KHÔNG còn dấu hiệu đang chạy', () => {
    trangThai.data = { status: 'submitted', validation_result: KET_QUA_DAY_DU };
    render(<SubmitPanel alphaId={7} />);

    expect(screen.getByTestId('gate-table')).toBeInTheDocument();
    expect(screen.getByTestId('submit-decision')).toBeInTheDocument();
    expect(screen.getByText(/rejected/)).toBeInTheDocument();
    expect(screen.getByText(/correlated_with:12/)).toBeInTheDocument();

    expect(screen.queryByTestId('submit-running')).not.toBeInTheDocument();
  });

  it('bấm nút Submit gọi useSubmitAlpha().mutate(alphaId)', () => {
    trangThai.data = { status: 'simulated', validation_result: null };
    render(<SubmitPanel alphaId={7} />);

    const btn = screen.getByTestId('submit-button');
    fireEvent.click(btn);

    expect(trangThai.mutate).toHaveBeenCalledTimes(1);
    expect(trangThai.mutate).toHaveBeenCalledWith(7);
  });

  it('nút Submit bị khoá khi mutation isPending', () => {
    trangThai.data = { status: 'simulated', validation_result: null };
    trangThai.isPending = true;
    render(<SubmitPanel alphaId={7} />);

    expect(screen.getByTestId('submit-button')).toBeDisabled();
  });

  it('useSubmission lỗi: hiện dấu hiệu lỗi, KHÔNG hiện trạng thái chưa từng nộp lẫn các dấu hiệu khác', () => {
    trangThai.isError = true;
    trangThai.error = new Error('Lỗi tải kiểm duyệt');
    render(<SubmitPanel alphaId={7} />);

    expect(screen.getByTestId('submit-error')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.getByText(/Lỗi tải kiểm duyệt/)).toBeInTheDocument();

    expect(screen.queryByTestId('submit-button')).not.toBeInTheDocument();
    expect(screen.queryByText(/chưa được nộp/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId('gate-table')).not.toBeInTheDocument();
    expect(screen.queryByTestId('submit-running')).not.toBeInTheDocument();
    expect(screen.queryByTestId('submit-decision')).not.toBeInTheDocument();
  });

  it('useSubmitAlpha thất bại: hiện thông báo lỗi cho người dùng', () => {
    trangThai.data = { status: 'simulated', validation_result: null };
    trangThai.isSubmitError = true;
    trangThai.submitError = new Error('Nộp kiểm duyệt thất bại do lỗi mạng');
    render(<SubmitPanel alphaId={7} />);

    expect(screen.getByTestId('submit-mutation-error')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.getByText(/Nộp kiểm duyệt thất bại do lỗi mạng/)).toBeInTheDocument();

    expect(screen.getByTestId('submit-button')).toBeInTheDocument();
    expect(screen.getByTestId('submit-button')).toBeEnabled();
  });

  it('cổng hiển thị OS theo hạng qua SubmitPanel: os_visible=false -> badge "OS pending" và ghi chú, không thấy "Chưa chạy"; os_visible=true -> thấy số liệu OS', () => {
    trangThai.data = {
      status: 'submitted',
      os_visible: false,
      validation_result: KET_QUA_DAY_DU,
    };
    const { rerender } = render(<SubmitPanel alphaId={7} />);

    const osRowPending = screen.getByTestId('gate-os');
    expect(osRowPending).toHaveTextContent('OS pending');
    expect(osRowPending).not.toHaveTextContent('Chưa chạy');
    expect(
      screen.getByText('Kết quả OS hiện khi đạt hạng Gold (trên 10.000 điểm Challenge).'),
    ).toBeInTheDocument();

    trangThai.data = {
      status: 'submitted',
      os_visible: true,
      validation_result: KET_QUA_DAY_DU,
    };
    rerender(<SubmitPanel alphaId={7} />);

    const osRowVisible = screen.getByTestId('gate-os');
    expect(osRowVisible).toHaveAttribute('data-passed', 'pass');
    expect(osRowVisible).toHaveTextContent('Đạt');
    expect(osRowVisible).not.toHaveTextContent('OS pending');
    expect(osRowVisible).toHaveTextContent('1.50');
    expect(osRowVisible).toHaveTextContent('0.50');
  });

  it('status os_testing hiển thị nhãn "Đang chạy OS"', () => {
    trangThai.data = { status: 'os_testing', validation_result: null };
    render(<SubmitPanel alphaId={7} />);
    expect(screen.getByText('Đang chạy OS')).toBeInTheDocument();
  });

  it('status decommissioned hiển thị nhãn "Đã dừng"', () => {
    trangThai.data = { status: 'decommissioned', validation_result: null };
    render(<SubmitPanel alphaId={7} />);
    expect(screen.getByText('Đã dừng')).toBeInTheDocument();
  });
});
