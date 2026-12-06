'use client';

import React from 'react';
import dynamic from 'next/dynamic';
import type { SimulationResult } from '@/lib/api/queries/simulations';

const PnlChart = dynamic(() => import('./pnl-chart').then((m) => m.PnlChart), {
  ssr: false,
});

export type ResultPanelStatus = 'rong' | 'dang-chay' | 'xong' | 'loi';

export interface ResultPanelProps {
  trangThai: ResultPanelStatus;
  tienDo: number;
  ketQua?: SimulationResult | null;
  loi?: string | null;
  onHuy: () => void;
  hideMetricsBar?: boolean;
  testPeriodYears?: number;
  revealed?: boolean;
  metric?: 'PnL' | 'Sharpe' | 'Turnover';
}

export function ResultPanel({
  trangThai,
  tienDo,
  ketQua,
  loi,
  onHuy,
  hideMetricsBar,
  testPeriodYears,
  revealed,
  metric,
}: ResultPanelProps) {
  if (trangThai === 'loi' || (loi && trangThai !== 'dang-chay' && trangThai !== 'xong')) {
    return (
      <div data-testid="sim-error" role="alert" className="alphas__message alphas__message--error">
        <div><span>{loi || 'An error occurred during simulation.'}</span></div>
      </div>
    );
  }

  const renderProgress = () => (
    <div data-testid="sim-progress" className="simulation__results">
      <div className="simulation__progress">
        <div className="simulation__progress-content">
          <div
            className="ui progress intro-step-6 simulation__bar"
            data-percent={Math.min(Math.max(tienDo, 0), 100)}
          >
            <div className="bar" style={{ width: `${Math.min(Math.max(tienDo, 0), 100)}%` }}>
              <div className="progress">{tienDo}%</div>
            </div>
          </div>
          <div className="simulation__cancel">
            <span> Simulations usually take a few minutes or more. </span>
            <br />
            <span> Click </span>
            <span
              className="simulation__cancel--here"
              role="button"
              tabIndex={0}
              data-testid="sim-cancel"
              onClick={onHuy}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') onHuy();
              }}
              style={{ cursor: 'pointer' }}
            >
              <span>here </span>
            </span>
            <span>to cancel the simulation.</span>
          </div>
          <div className="simulation__tip">
            <h4 className="simulation__tip-title"><span>TIP</span></h4>
            <div className="simulation__tip-content">
              <div>
                Check out the alpha examples{' '}
                <a
                  className="flash-messages-input--link"
                  target="_blank"
                  rel="noopener noreferrer"
                  href="https://platform.worldquantbrain.com/learn/documentation/create-alphas/19-alpha-examples"
                >
                  here
                </a>
                . Can you improve these alphas and submit?
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );

  if (trangThai === 'dang-chay') {
    return renderProgress();
  }

  if (trangThai === 'xong') {
    if (!ketQua) {
      return renderProgress();
    }
    return (
      <PnlChart
        result={ketQua}
        hideMetricsBar={hideMetricsBar}
        hideHeader
        testPeriodYears={testPeriodYears}
        revealed={revealed}
        metric={metric}
      />
    );
  }

  return (
    <div data-testid="sim-empty" className="simulation__results">
      <div className="simulation__progress">
        <div className="simulation__cancel">
          <span> Simulate an alpha to view the results here. </span>
        </div>
      </div>
    </div>
  );
}
