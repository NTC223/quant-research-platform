import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { PnlChart, buildPnlSeries, splitPnlSeriesByTestPeriod } from './pnl-chart';

const ketQua: any = {
  simulation_id: 1,
  sharpe: 1.82,
  returns: 0.0278,
  max_drawdown: -0.0832,
  equity_curve: { dates: ['2020-01-01', '2020-01-02'], values: [20000100, 20000250] },
  daily_returns: { dates: ['2020-01-01', '2020-01-02'], values: [100, 150] },
};

describe('buildPnlSeries', () => {
  it('cộng dồn daily_returns TỪ 0, không đọc equity_curve tuyệt đối', () => {
    expect(buildPnlSeries(ketQua)).toEqual([
      { date: '2020-01-01', pnl: 100 },
      { date: '2020-01-02', pnl: 250 },
    ]);
  });

  it('daily_returns rỗng thì trả mảng rỗng, không nổ', () => {
    const rong: any = { ...ketQua, daily_returns: { dates: [], values: [] } };
    expect(buildPnlSeries(rong)).toEqual([]);
  });
});

describe('splitPnlSeriesByTestPeriod', () => {
  const nam5 = [
    { date: '2019-06-01', pnl: 10 },
    { date: '2020-06-01', pnl: 20 },
    { date: '2021-06-01', pnl: 30 },
    { date: '2022-06-01', pnl: 40 },
    { date: '2023-06-01', pnl: 50 },
  ];

  it('testPeriodYears=0 -- không tách, toàn bộ là train', () => {
    expect(splitPnlSeriesByTestPeriod(nam5, 0)).toEqual({ train: nam5, test: [] });
  });

  it('1 năm test (2023) -- điểm biên 2023 lặp lại ở CUỐI train VÀ ĐẦU test để nối liền', () => {
    const { train, test } = splitPnlSeriesByTestPeriod(nam5, 1);
    expect(train).toEqual([nam5[0], nam5[1], nam5[2], nam5[3], nam5[4]]);
    expect(test).toEqual([nam5[4]]);
  });

  it('2 năm test (2022-2023) -- biên là điểm đầu tiên của 2022', () => {
    const { train, test } = splitPnlSeriesByTestPeriod(nam5, 2);
    expect(train).toEqual([nam5[0], nam5[1], nam5[2], nam5[3]]);
    expect(test).toEqual([nam5[3], nam5[4]]);
  });

  it('testPeriodYears >= toàn bộ số năm -- train rỗng, test là cả series', () => {
    expect(splitPnlSeriesByTestPeriod(nam5, 5)).toEqual({ train: [], test: nam5 });
  });

  it('series rỗng -- không nổ, trả train/test đều rỗng', () => {
    expect(splitPnlSeriesByTestPeriod([], 1)).toEqual({ train: [], test: [] });
  });
});

describe('PnlChart', () => {
  it('ô chọn chỉ số PnL không bị khoá -- WorldQuant cho chọn thật, không phải trang trí', () => {
    render(<PnlChart result={ketQua} />);
    expect(screen.getByRole('combobox', { name: 'Chart metric' })).toBeEnabled();
  });

  it('hiện ba chỉ số lấy TỪ kết quả, không phải số viết cứng', () => {
    render(<PnlChart result={ketQua} />);
    expect(screen.getByTestId('metric-sharpe')).toHaveTextContent('1.82');
    expect(screen.getByTestId('metric-returns')).toHaveTextContent('2.78%');
    expect(screen.getByTestId('metric-maxdd')).toHaveTextContent('-8.32%');
  });

  it('đổi kết quả thì số đổi theo -- chốt chặn số viết cứng', () => {
    const khac = { ...ketQua, sharpe: -0.5, returns: -0.1, max_drawdown: -0.4 } as never;
    render(<PnlChart result={khac} />);
    expect(screen.getByTestId('metric-sharpe')).toHaveTextContent('-0.50');
    expect(screen.getByTestId('metric-sharpe')).not.toHaveTextContent('1.82');
  });

  it('daily_returns rỗng thì không nổ', () => {
    const rong = { ...ketQua, daily_returns: { dates: [], values: [] } } as never;
    render(<PnlChart result={rong} />);
    expect(screen.getByTestId('pnl-chart')).toBeInTheDocument();
  });
});

import { buildSharpeSeries, buildTurnoverSeries } from './pnl-chart';

describe('series theo metric', () => {
  it('Turnover ưu tiên chuỗi theo ngày, bỏ null, nhân 100', () => {
    const out = buildTurnoverSeries({
      daily_returns: { dates: ['2024-01-02', '2024-01-03'], values: [1, 2], turnover: [null, 0.25] },
    });
    expect(out).toEqual([{ date: '2024-01-03', pnl: 25 }]);
  });
  it('Turnover lùi về yearly_metrics khi kết quả cũ', () => {
    const out = buildTurnoverSeries({
      daily_returns: { dates: ['2023-12-29', '2024-01-02'], values: [1, 2] },
      yearly_metrics: { '2023': { turnover: 0.3 } },
    });
    expect(out).toEqual([{ date: '2023-12-29', pnl: 30 }]);
  });
  it('Sharpe tích luỹ: bắt đầu ở phiên thứ 50, ngày cuối bằng Sharpe tổng', () => {
    const dates = Array.from({ length: 60 }, (_, i) => `2024-01-${i}`);
    const values = dates.map((_, i) => (i % 2 ? 1 : 3));
    const out = buildSharpeSeries({ daily_returns: { dates, values } });
    expect(out).toHaveLength(11);
    expect(out[0].date).toBe(dates[49]);
    const mean = values.reduce((a, b) => a + b, 0) / 60;
    const sd = Math.sqrt(values.reduce((a, b) => a + (b - mean) ** 2, 0) / 59);
    expect(out[out.length - 1].pnl).toBeCloseTo((mean / sd) * Math.sqrt(252), 6);
  });
});
