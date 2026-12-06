'use client';

import { useEffect, useState } from 'react';
import dynamic from 'next/dynamic';

import { ErrorState } from '@/components/data/error-state';
import { fitnessRatingIconSuffix, formatDate, formatFitnessRating, formatMetric } from '@/components/data/format';
import { StatusBadge } from '@/components/data/status-badge';
import { TooltipWbs } from '@/components/data/tooltip-wbs';
import { SubmitPanel } from '@/components/submit/submit-panel';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { useAlpha } from '@/lib/api/queries/alphas';
import type { components } from '@/lib/api/schema';

import { AlphaEditForm } from './_components/alpha-edit-form';

type Alpha = components['schemas']['AlphaResponse'];

const PnlChart = dynamic(() => import('@/components/simulate/pnl-chart').then((m) => m.PnlChart), {
  ssr: false,
});

function useResolvedParams<T>(params: Promise<T>): T | null {
  const [resolved, setResolved] = useState<T | null>(null);

  useEffect(() => {
    let active = true;
    params.then((val) => {
      if (active) setResolved(val);
    });
    return () => {
      active = false;
    };
  }, [params]);

  return resolved;
}

export default function AlphaDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const resolved = useResolvedParams(params);
  const idParam = resolved?.id;
  const id = idParam !== undefined ? Number(idParam) : NaN;
  const [editing, setEditing] = useState(false);
  const query = useAlpha(Number.isFinite(id) ? id : null);
  const [updatedAlpha, setUpdatedAlpha] = useState<Alpha | null>(null);

  if (query.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-3xl" />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!query.data) return null;

  const alpha = updatedAlpha ?? query.data;

  return (
    <div className={`app-alpha-${alpha.id}`}>
      <section className="alpha">
        <header className="alpha__header">
          <div className="alpha__header-logo">
            <div
              className={`alpha__header-icon alpha__header-icon--${
                alpha.status === 'draft' ? 'unsubmitted' : alpha.status
              }`}
            >
              <StatusBadge status={alpha.status} />
            </div>
            <div className="alpha__header-date">
              <span>Created</span>&nbsp;{formatDate(alpha.created_at)}
            </div>
          </div>
          <div className="alpha__header-title">{alpha.name}</div>
          <div className="alpha__header-actions">
            <Button variant="outline" size="sm" onClick={() => setEditing((v) => !v)}>
              Sửa
            </Button>
            <div>
              <button className="alpha__header-add" type="button" disabled>
                <span>Add Alpha to a List</span>
              </button>
            </div>
            <span className="alpha__header-star" />
            <span className="alpha__header-visualization--selected" />
            <span className="alpha__header-settings" />
          </div>
        </header>

        {editing && (
          <div className="alphas-details-content__box" style={{ margin: '16px 24px' }}>
            <AlphaEditForm
              alpha={alpha}
              onDone={(data) => {
                if (data) setUpdatedAlpha(data);
                setEditing(false);
              }}
            />
          </div>
        )}

        <div className="alpha__content">
          <div className="alpha__column">
            <div className="alpha__code">
              <div className="alphas-details-content__box">
                <div id="alpha-code-container" className="alpha_code">
                  <header className="alpha_code__header">
                    <span>Code</span>
                  </header>
                  <div className="code-sample-content">
                    <pre
                      style={{
                        margin: 0,
                        padding: '12px 16px',
                        background: '#1e1e1e',
                        color: '#d4d4d4',
                        fontFamily: 'monospace',
                        fontSize: '13px',
                        lineHeight: '1.5',
                        overflowX: 'auto',
                        borderRadius: '4px',
                      }}
                    >
                      {alpha.raw_code}
                    </pre>
                  </div>
                  <div className="alpha_code__table">
                    <h6 className="alpha_code__table-title">
                      <span>Simulation Settings</span>
                    </h6>
                    <div className="alpha_code__table--data">
                      <table className="ui small table summary-table">
                        <thead>
                          <tr className="summary-table-head">
                            <th className="summary-table-cell-left">
                              <span>Instrument Type</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Region</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Universe</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Language</span>
                            </th>
                            <th className="summary-table-cell-right">
                              <span>Decay</span>
                            </th>
                            <th className="summary-table-cell-right">
                              <span>Delay</span>
                            </th>
                            <th className="summary-table-cell-right">
                              <span>Truncation</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Neutralization</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Pasteurization</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>NaN Handling</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Unit Handling</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Max Trade</span>
                            </th>
                            <th className="summary-table-cell-left">
                              <span>Max Position</span>
                            </th>
                          </tr>
                        </thead>
                        <tbody></tbody>
                      </table>
                    </div>
                  </div>
                  <div className="alpha_code__actions">
                    <button className="ui button button--primary button--md" disabled type="button">
                      <span>Clone Alpha</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>

            {alpha.metrics?.daily_returns && (
              <div className="alpha__chart">
                <div className="alphas-details__test-period-control">
                  <button className="button button--secondary intro-step-7-1" type="button">
                    <span>Show test period</span>
                  </button>
                  <span>
                    <span>
                      Test period and overall stats are hidden by default when test period is
                      specified.
                    </span>
                  </span>
                </div>
                <div
                  className="intro-step-7 alphas-details-content__box intro-step-7 alphas-details-content__box--alphas-details intro-step-7 alphas-details-content__box--has-navigator"
                  id="alphas-chart"
                >
                  <PnlChart
                    result={{
                      sharpe: alpha.metrics.sharpe,
                      returns: alpha.metrics.returns,
                      max_drawdown: alpha.metrics.max_drawdown,
                      daily_returns: alpha.metrics.daily_returns,
                    }}
                  />
                </div>
              </div>
            )}
            <div />
          </div>

          <div className="alpha__column">
            {alpha.metrics && (
              <div className="alpha__summary">
                <div className="alphas-details-content__box">
                  <div className="intro-step-8">
                    <div className="summary__header">
                      <div className="summary__title">IS Summary</div>
                      <ul className="summary__stage">
                        <li className="summary__stage-label">
                          <span>Period</span>
                        </li>
                        <li className="summary__stage-item">
                          <button
                            type="button"
                            className="summary__stage-item-btn summary__stage-item-btn--available summary__stage-item-btn--active"
                          >
                            TRAIN
                          </button>
                        </li>
                        <li className="summary__stage-item">
                          <button
                            type="button"
                            disabled
                            className="summary__stage-item-btn summary__stage-item-btn--unavailable"
                          >
                            TEST
                          </button>
                        </li>
                        <li className="summary__stage-item">
                          <button
                            type="button"
                            disabled
                            className="summary__stage-item-btn summary__stage-item-btn--unavailable"
                          >
                            IS
                          </button>
                        </li>
                        <li className="summary__stage-item">
                          <button
                            type="button"
                            disabled
                            className="summary__stage-item-btn summary__stage-item-btn--unavailable"
                          >
                            OS
                          </button>
                        </li>
                      </ul>
                    </div>
                    <div className="summary__status-container">
                      <div className="summary__status">
                        <div className="summary__status-button">
                          <div
                            className={`summary__status-button-icon summary__status-button-icon--${fitnessRatingIconSuffix(formatFitnessRating(alpha.metrics.fitness, alpha.metrics.fitness_rating))}`}
                          />
                          <span>{formatFitnessRating(alpha.metrics.fitness, alpha.metrics.fitness_rating)}</span>
                        </div>
                      </div>
                      <div className="summary__status">
                        <div className="summary__status-button summary__status-button--classification">
                          <div className="summary__status-button-icon summary__status-button-icon--classification" />
                          <div className="summary__status-classification-text">
                            Single Data Set Alpha
                          </div>
                          <TooltipWbs id="matching-classification" btnClassName="tooltip-wbs__btn--theme" />
                        </div>
                      </div>
                    </div>
                    <div>
                      <div className="accordion ui">
                        <div className="active title">
                          <div className="title sumary__metrics">
                            <div className="summary-metrics-aggregate">
                              <div className="summary-metrics-aggregate-title">
                                <span>Aggregate Data</span>
                              </div>
                              <div className="summary-metrics-aggregate-data" />
                            </div>
                            <div className="summary-metrics-info">
                              <div className="summary-metrics-info summary-metrics-info--title">
                                Sharpe<TooltipWbs id="sharpe" />
                              </div>
                              <div className="summary-metrics-info summary-metrics-info--data">
                                {formatMetric(alpha.metrics.sharpe)}
                              </div>
                            </div>
                            <div className="summary-metrics-info">
                              <div className="summary-metrics-info summary-metrics-info--title">
                                Turnover<TooltipWbs id="turnover" />
                              </div>
                              <div className="summary-metrics-info summary-metrics-info--data">
                                {formatMetric(alpha.metrics.turnover, 'percent', 1)}
                              </div>
                            </div>
                            <div className="summary-metrics-info">
                              <div className="summary-metrics-info summary-metrics-info--title">
                                Fitness<TooltipWbs id="fitness" />
                              </div>
                              <div className="summary-metrics-info summary-metrics-info--data">
                                {formatMetric(alpha.metrics.fitness)}
                              </div>
                            </div>
                            <div className="summary-metrics-info">
                              <div className="summary-metrics-info summary-metrics-info--title">
                                Returns<TooltipWbs id="returns" />
                              </div>
                              <div className="summary-metrics-info summary-metrics-info--data">
                                {formatMetric(alpha.metrics.returns, 'percent')}
                              </div>
                            </div>
                            <div className="summary-metrics-info">
                              <div className="summary-metrics-info summary-metrics-info--title">
                                Drawdown<TooltipWbs id="drawdown" />
                              </div>
                              <div className="summary-metrics-info summary-metrics-info--data">
                                {formatMetric(alpha.metrics.max_drawdown, 'percent')}
                              </div>
                            </div>
                            <div className="summary-metrics-info">
                              <div className="summary-metrics-info summary-metrics-info--title">
                                Margin<TooltipWbs id="margin" />
                              </div>
                              <div className="summary-metrics-info summary-metrics-info--data">
                                {formatMetric(alpha.metrics.margin, 'permyriad')}
                              </div>
                            </div>
                            <div className="summary__metrics-arrow summary__metrics-arrow--up" />
                          </div>
                        </div>
                        <div className="content active">
                          <div className="content">
                            {alpha.metrics.yearly_metrics &&
                              Object.keys(alpha.metrics.yearly_metrics).length > 0 && (
                                <table className="ui small table summary-table">
                                  <thead>
                                    <tr className="summary-table-head summary-table-head--simulation summary-table-head--is">
                                      <th className="summary-table-cell-left">
                                        <span>Year</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Sharpe</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Turnover</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Fitness</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Returns</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Drawdown</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Margin</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Long Count</span>
                                      </th>
                                      <th className="summary-table-cell-right">
                                        <span>Short Count</span>
                                      </th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {Object.entries(
                                      alpha.metrics.yearly_metrics as Record<
                                        string,
                                        {
                                          sharpe?: number;
                                          returns?: number;
                                          max_drawdown?: number;
                                          turnover?: number;
                                          fitness?: number;
                                          margin?: number;
                                          long_count?: number;
                                          short_count?: number;
                                        }
                                      >,
                                    )
                                      .sort(([a], [b]) => a.localeCompare(b))
                                      .map(([year, m]) => (
                                        <tr
                                          key={year}
                                          className="summary-table-body summary-table-body--simulation summary-table-body--is stage-TRAIN"
                                        >
                                          <td className="summary-table-cell-left">{year}</td>
                                          <td className="summary-table-cell-right">
                                            {formatMetric(m.sharpe)}
                                          </td>
                                          <td className="summary-table-cell-right">
                                            {m.turnover !== undefined
                                              ? formatMetric(m.turnover, 'percent', 1)
                                              : '—'}
                                          </td>
                                          <td className="summary-table-cell-right">
                                            {m.fitness !== undefined
                                              ? formatMetric(m.fitness)
                                              : '—'}
                                          </td>
                                          <td className="summary-table-cell-right">
                                            {formatMetric(m.returns, 'percent')}
                                          </td>
                                          <td className="summary-table-cell-right">
                                            {formatMetric(m.max_drawdown, 'percent')}
                                          </td>
                                          <td className="summary-table-cell-right">
                                            {m.margin !== undefined
                                              ? formatMetric(m.margin, 'permyriad')
                                              : '—'}
                                          </td>
                                          <td className="summary-table-cell-right">
                                            {m.long_count !== undefined
                                              ? String(m.long_count)
                                              : '—'}
                                          </td>
                                          <td className="summary-table-cell-right">
                                            {m.short_count !== undefined
                                              ? String(m.short_count)
                                              : '—'}
                                          </td>
                                        </tr>
                                      ))}
                                  </tbody>
                                </table>
                              )}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            )}
            <div id="alphas-correlation" className="alpha__is-correlation" />
            <div className="alpha__is-performanceComparison" />
            <div className="alpha__properties">
              <div id="alpha-properties" className="alphas-details-content__box">
                <div className="alphas_properties">
                  <div>
                    <div className="ui grid grid-account">
                      <div className="sixteen wide computer sixteen wide mobile column">
                        <header className="alphas_properties__header">
                          <span>Properties</span>
                          <div className="alphas_properties__header--save">
                            <span>Last saved {formatDate(alpha.updated_at)}</span>
                          </div>
                        </header>
                      </div>
                      <div className="sixteen wide computer sixteen wide mobile column">
                        <span className="alpha-id-copy alpha-properties__alpha-id">
                          <span className="alpha-id-copy__label">
                            <span>Alpha ID</span>:
                          </span>
                          <span className="alpha-id-copy__value">{alpha.id}</span>
                          <button
                            className="copy-to-clipboard copy-to-clipboard--alpha-id"
                            type="button"
                            onClick={() => {
                              if (typeof navigator !== 'undefined' && navigator.clipboard) {
                                navigator.clipboard.writeText(String(alpha.id));
                              }
                            }}
                          />
                        </span>
                      </div>
                      <div className="eight wide computer sixteen wide mobile column">
                        <div className="form__field-set form__field-set--alpha-properties">
                          <label className="form__label">
                            <span>Name</span>
                          </label>
                          <div className="ui input form__input">
                            <input
                              placeholder={`Currently '${alpha.name}'`}
                              type="text"
                              defaultValue={alpha.name}
                              readOnly
                              name="name"
                            />
                          </div>
                          <div className="input__error" />
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="alphas__message" />
        <div className="alphas-details-content__actions">
          <SubmitPanel alphaId={alpha.id} />
        </div>
      </section>
    </div>
  );
}

