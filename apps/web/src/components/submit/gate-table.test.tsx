import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { GateTable } from './gate-table';

describe('GateTable (P2: hiển thị danh sách check, không tự tính)', () => {
  it('render danh sách check theo status (pass → "Đạt", fail → "Trượt", pending → "OS pending") mà không dùng thresholds_used', () => {
    render(
      <GateTable
        result={{
          decision: 'rejected',
          reason: 'os_failed',
          stage: 2,
          settings_used: {},
          checks: [
            {
              stage: 1,
              name: 'POOL_CORRELATION_IS',
              status: 'pass',
              value: 0.25,
              threshold: 0.70,
              detail: {},
            },
            {
              stage: 2,
              name: 'OS_SHARPE',
              status: 'fail',
              value: 0.30,
              threshold: 0.50,
              detail: {},
            },
            {
              stage: 2,
              name: 'OS_IS_SHARPE_RATIO',
              status: 'pending',
              value: null,
              threshold: null,
              detail: {},
            },
          ],
        }}
        os_visible={true}
      />
    );

    expect(screen.getByText('POOL_CORRELATION_IS')).toBeInTheDocument();
    expect(screen.getByText('OS_SHARPE')).toBeInTheDocument();
    expect(screen.getByText('OS_IS_SHARPE_RATIO')).toBeInTheDocument();

    expect(screen.getByText('Đạt')).toBeInTheDocument();
    expect(screen.getByText('Trượt')).toBeInTheDocument();
    expect(screen.getByText('OS pending')).toBeInTheDocument();
  });

  it('ghi chú lấy từ detail: against → "So với #<id>", trigger → "Trigger #<n> ngày <d>"', () => {
    render(
      <GateTable
        result={{
          decision: 'rejected',
          reason: 'correlated',
          stage: 2,
          settings_used: {},
          checks: [
            { stage: 1, name: 'POOL_CORRELATION_IS', status: 'fail', value: 0.91, threshold: 0.70, detail: { against: 12 } },
            { stage: 2, name: 'OS_SURVIVAL', status: 'fail', value: null, threshold: null, detail: { trigger: 2, day: '2025-03-14' } },
          ],
        }}
        os_visible={true}
      />
    );

    expect(screen.getByText('So với #12')).toBeInTheDocument();
    expect(screen.getByText('Trigger #2 ngày 2025-03-14')).toBeInTheDocument();
  });

  it('os_visible === false: ẩn các check stage == 2 (fail-closed: status thành "OS pending", giá trị/ngưỡng "—", ghi chú hạng Gold)', () => {
    render(
      <GateTable
        result={{
          decision: 'admitted',
          reason: null,
          stage: 2,
          settings_used: {},
          checks: [
            {
              stage: 1,
              name: 'POOL_CORRELATION_IS',
              status: 'pass',
              value: 0.25,
              threshold: 0.70,
              detail: {},
            },
            {
              stage: 2,
              name: 'OS_SHARPE',
              status: 'pass',
              value: 1.5,
              threshold: 0.5,
              detail: {},
            },
          ],
        }}
        os_visible={false}
      />
    );

    expect(screen.getByText('POOL_CORRELATION_IS')).toBeInTheDocument();
    expect(screen.getByText('Đạt')).toBeInTheDocument();

    expect(screen.getByText('OS_SHARPE')).toBeInTheDocument();
    expect(screen.getByText('OS pending')).toBeInTheDocument();
    expect(
      screen.getByText('Kết quả OS hiện khi đạt hạng Gold (trên 10.000 điểm Challenge).'),
    ).toBeInTheDocument();
  });

  it('os_visible === true: hiển thị đầy đủ giá trị và ngưỡng của check stage 2', () => {
    render(
      <GateTable
        result={{
          decision: 'admitted',
          reason: null,
          stage: 2,
          settings_used: {},
          checks: [
            {
              stage: 2,
              name: 'OS_SHARPE',
              status: 'pass',
              value: 1.5,
              threshold: 0.5,
              detail: {},
            },
          ],
        }}
        os_visible={true}
      />
    );

    expect(screen.getByText('OS_SHARPE')).toBeInTheDocument();
    expect(screen.getByText('Đạt')).toBeInTheDocument();
    expect(screen.getByText('1.50')).toBeInTheDocument();
    expect(screen.getByText('0.50')).toBeInTheDocument();
  });

  it('chịu được result null hoặc checks rỗng mà không nổ', () => {
    render(<GateTable result={null} os_visible={true} />);
    expect(screen.getByTestId('gate-table')).toBeInTheDocument();
  });

  it('khi os_visible và có các trường sharpe_60…: hiện bảng "OS Summary" với đầy đủ cột và "—" cho giá trị null', () => {
    render(
      <GateTable
        result={{
          decision: 'admitted',
          reason: null,
          stage: 2,
          settings_used: {},
          os: {
            sharpe: 1.5,
            returns: 0.2,
            sharpe_60: 1.25,
            sharpe_125: 1.1,
            sharpe_250: 0.95,
            sharpe_500: null,
            os_is_ratio: 0.85,
            pre_close_sharpe: null,
            pre_close_ratio: null,
          },
          checks: [],
        }}
        os_visible={true}
      />
    );

    expect(screen.getByText('OS Summary')).toBeInTheDocument();
    expect(screen.getByText('Sharpe 60')).toBeInTheDocument();
    expect(screen.getByText('Sharpe 125')).toBeInTheDocument();
    expect(screen.getByText('Sharpe 250')).toBeInTheDocument();
    expect(screen.getByText('Sharpe 500')).toBeInTheDocument();
    expect(screen.getByText('OS/IS Ratio')).toBeInTheDocument();
    expect(screen.getByText('Pre-Close Sharpe')).toBeInTheDocument();
    expect(screen.getByText('Pre-Close Ratio')).toBeInTheDocument();

    expect(screen.getByText('1.25')).toBeInTheDocument();
    expect(screen.getByText('1.10')).toBeInTheDocument();
    expect(screen.getByText('0.95')).toBeInTheDocument();
    expect(screen.getByText('0.85')).toBeInTheDocument();
    const dashes = screen.getAllByText('—');
    expect(dashes.length).toBeGreaterThanOrEqual(3);
  });

  it('khi không os_visible: không hiện số liệu OS Summary', () => {
    render(
      <GateTable
        result={{
          decision: 'admitted',
          reason: null,
          stage: 2,
          settings_used: {},
          os: {
            sharpe: 1.5,
            returns: 0.2,
            sharpe_60: 1.25,
            sharpe_125: 1.1,
            sharpe_250: 0.95,
            sharpe_500: null,
            os_is_ratio: 0.85,
            pre_close_sharpe: null,
            pre_close_ratio: null,
          },
          checks: [],
        }}
        os_visible={false}
      />
    );

    expect(screen.queryByText('OS Summary')).not.toBeInTheDocument();
    expect(screen.queryByText('1.25')).not.toBeInTheDocument();
    expect(screen.queryByText('1.10')).not.toBeInTheDocument();
    expect(screen.queryByText('0.85')).not.toBeInTheDocument();
  });

  it('metric 0.0 hiển thị "0.00" trong DOM', () => {
    render(
      <GateTable
        result={{
          decision: 'admitted',
          reason: null,
          stage: 1,
          settings_used: {},
          checks: [
            {
              stage: 1,
              name: 'POOL_CORRELATION_IS',
              status: 'pass',
              value: 0.0,
              threshold: 0.0,
              detail: {},
            },
          ],
        }}
        os_visible={true}
      />
    );

    expect(screen.getAllByText('0.00').length).toBeGreaterThanOrEqual(1);
  });

  it('bản ghi cũ có os nhưng thiếu khoá sharpe_60 khi os_visible=true -> KHÔNG hiện khối OS Summary', () => {
    render(
      <GateTable
        result={{
          decision: 'admitted',
          reason: null,
          stage: 2,
          settings_used: {},
          os: {
            sharpe: 1.5,
            returns: 0.2,
          },
          checks: [],
        }}
        os_visible={true}
      />
    );

    expect(screen.queryByText('OS Summary')).not.toBeInTheDocument();
  });
});

