'use client';

import { useEffect, useState, type CSSProperties, type RefObject } from 'react';
import { createPortal } from 'react-dom';

export interface ColumnOption {
  value: string;
  label: string;
}

export const COLUMN_GROUPS: { title: string; columns: ColumnOption[] }[] = [
  {
    title: 'Summary',
    columns: [
      { value: 'alphaId', label: 'ID' },
      { value: 'name', label: 'Name' },
      { value: 'type', label: 'Type' },
      { value: 'language_settings', label: 'Language' },
      { value: 'dateCreated', label: 'Date Created (EST)' },
    ],
  },
  {
    title: 'Properties',
    columns: [
      { value: 'category', label: 'Category' },
      { value: 'color', label: 'Color' },
      { value: 'hidden', label: 'Hidden' },
    ],
  },
  {
    title: 'Settings',
    columns: [
      { value: 'region_settings', label: 'Region' },
      { value: 'instrumentType_settings', label: 'Instrument Type' },
      { value: 'universe_settings', label: 'Universe' },
      { value: 'delay_settings', label: 'Delay' },
      { value: 'decay_settings', label: 'Decay' },
      { value: 'neutralization_settings', label: 'Neutralization' },
      { value: 'truncation_settings', label: 'Truncation' },
      { value: 'lookback_settings', label: 'Lookback' },
      { value: 'pasteurization_settings', label: 'Pasteurization' },
    ],
  },
  {
    title: 'Performance',
    columns: [
      { value: 'sharpe_is', label: 'Sharpe' },
      { value: 'returns_is', label: 'Returns' },
      { value: 'pnl_is', label: 'PnL' },
      { value: 'turnover_is', label: 'Turnover' },
      { value: 'drawdown_is', label: 'Drawdown' },
      { value: 'margin_is', label: 'Margin' },
      { value: 'fitness_is', label: 'Fitness' },
      { value: 'bookSize_is', label: 'Book Size' },
      { value: 'longCount_is', label: 'Long Count' },
      { value: 'shortCount_is', label: 'Short Count' },
    ],
  },
];

export const DEFAULT_VISIBLE_COLUMNS: Set<string> = new Set([
  'alphaId',
  'name',
  'type',
  'language_settings',
  'dateCreated',
  'region_settings',
  'universe_settings',
  'sharpe_is',
  'returns_is',
  'turnover_is',
  'bookSize_is',
]);

export function AlphaSelectColumns({
  open,
  anchorRef,
  value,
  onApply,
  onClose,
}: {
  open: boolean;
  anchorRef: RefObject<HTMLElement>;
  value: Set<string>;
  onApply: (next: Set<string>) => void;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState<Set<string>>(value);
  const [style, setStyle] = useState<CSSProperties>({ position: 'absolute', top: -9999, left: -9999 });

  useEffect(() => {
    if (open) setDraft(new Set(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open || !anchorRef.current) return;
    const r = anchorRef.current.getBoundingClientRect();
    setStyle({ position: 'absolute', top: r.top + window.scrollY, left: r.right + window.scrollX });
  }, [open, anchorRef]);

  if (!open || typeof document === 'undefined') return null;

  const toggle = (col: string) => {
    setDraft((prev) => {
      const next = new Set(prev);
      if (next.has(col)) next.delete(col);
      else next.add(col);
      return next;
    });
  };

  return createPortal(
    <div data-suir-portal="true">
      <div style={{ display: 'flex', position: 'absolute', inset: '0px auto auto 0px', zIndex: 1900, ...style }}>
        <div className="ui right center popup transition visible" style={{ left: 'auto', right: 'auto', position: 'initial' }}>
          <div className="selectColumns">
            <div className="selectColumns__header">
              <div className="selectColumns__header-title">
                <span>Select Columns</span>
              </div>
              <div className="selectColumns__header-close" onClick={onClose}>
                {' '}
                ×{' '}
              </div>
            </div>
            <div className="selectColumns__options">
              {COLUMN_GROUPS.map((group) => (
                <div key={group.title} className={`selectColumns__options-${group.title}`}>
                  <div className="selectColumns__options-title">{group.title}</div>
                  {group.columns.map((col) => {
                    const checked = draft.has(col.value);
                    return (
                      <div
                        key={col.value}
                        className={checked ? 'ui checked checkbox' : 'ui checkbox'}
                        onClick={() => toggle(col.value)}
                      >
                        <input
                          className="hidden"
                          readOnly
                          tabIndex={0}
                          type="checkbox"
                          value={col.value}
                          checked={checked}
                          onChange={() => {}}
                        />
                        <label>{col.label}</label>
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
            <div className="selectColumns__buttons">
              <button type="button" className="ui button button button--secondary" onClick={() => setDraft(new Set(DEFAULT_VISIBLE_COLUMNS))}>
                Reset
              </button>
              <button
                type="button"
                className="ui button button button--primary"
                onClick={() => {
                  onApply(draft);
                  onClose();
                }}
              >
                Apply
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
