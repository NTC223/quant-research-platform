'use client';

import { useState } from 'react';

import { MultiSelectFilter } from './alpha-column-filters';
import {
  FIELD_DEFS,
  type FieldDef,
  type FilterCond,
  type FilterOp,
  OP_LABELS,
  opsFor,
} from './alpha-filter-model';

const PLACEHOLDER = 'Select filter type';
const OP_PLACEHOLDER = 'Select an operator';

function Dropdown<T extends string>({
  value,
  placeholder,
  items,
  disabled,
  onSelect,
}: {
  value: T | null;
  placeholder: string;
  items: Array<{ value: T; label: string }>;
  disabled?: boolean;
  onSelect: (v: T) => void;
}) {
  const [open, setOpen] = useState(false);
  const current = items.find((i) => i.value === value);
  return (
    <div
      className={`ui${disabled ? ' disabled' : ' selection'} dropdown form__select dropdown-custom${open ? ' active visible' : ''}`}
      role="listbox"
      tabIndex={0}
      onClick={() => !disabled && setOpen((v) => !v)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node)) setOpen(false);
      }}
    >
      <div className={current ? 'divider text' : 'divider default text'} role="alert">
        {current ? current.label : placeholder}
      </div>
      <i aria-hidden="true" className="dropdown icon" />
      <div className={`menu transition${open ? ' visible' : ''}`}>
        {items.map((it) => (
          <div
            key={it.value}
            className={it.value === value ? 'selected item' : 'item'}
            role="option"
            onClick={(e) => {
              e.stopPropagation();
              onSelect(it.value);
              setOpen(false);
            }}
          >
            <span className="text">{it.label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function toCond(def: FieldDef, op: FilterOp, a: string, b: string, list: string[]): FilterCond | null {
  const num = (s: string) => (s.trim() !== '' && Number.isFinite(Number(s)) ? Number(s) : null);
  if (def.kind === 'enum' || def.kind === 'tag') {
    if (def.kind === 'tag' && op === 'contains') return a.trim() ? { field: def.key, op, value: a.trim() } : null;
    if (op === 'in') return list.length ? { field: def.key, op, value: list } : null;
    return a ? { field: def.key, op, value: a } : null;
  }
  if (def.kind === 'text') return a.trim() ? { field: def.key, op, value: a.trim() } : null;
  const conv = (s: string) => (def.kind === 'number' ? num(s) : /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : null);
  if (op === 'between') {
    const lo = conv(a);
    const hi = conv(b);
    return lo !== null && hi !== null ? { field: def.key, op, value: [lo, hi] } : null;
  }
  const v = conv(a);
  return v === null ? null : { field: def.key, op, value: v };
}

export function AlphaFilterBuilder({
  open,
  options = {},
  onAdd = () => {},
  onReset = () => {},
}: {
  open: boolean;
  options?: Record<string, string[]>;
  onAdd?: (cond: FilterCond) => void;
  onReset?: () => void;
}) {
  const [fieldKey, setFieldKey] = useState<string | null>(null);
  const [op, setOp] = useState<FilterOp | null>(null);
  const [a, setA] = useState('');
  const [b, setB] = useState('');
  const [list, setList] = useState<string[]>([]);

  const def = FIELD_DEFS.find((f) => f.key === fieldKey) ?? null;
  const cond = def && op ? toCond(def, op, a, b, list) : null;

  const clearValue = () => {
    setA('');
    setB('');
    setList([]);
  };
  const opts = def ? (options[def.optionsKey ?? ''] ?? []) : [];

  const valueInputs = () => {
    if (!def || !op) {
      return (
        <div className="ui disabled input form__input">
          <input type="text" disabled aria-label="Filter value" />
        </div>
      );
    }
    if ((def.kind === 'enum' || def.kind === 'tag') && op === 'in') {
      return <MultiSelectFilter id="filter-value" label={def.label} options={opts} value={list} onChange={setList} />;
    }
    if (def.kind === 'enum') {
      return (
        <Dropdown
          value={a || null}
          placeholder="Select a value"
          items={opts.map((o) => ({ value: o, label: o }))}
          onSelect={setA}
        />
      );
    }
    const type = def.kind === 'number' ? 'number' : def.kind === 'date' ? 'date' : 'text';
    return (
      <div className="ui input form__input" style={{ display: 'flex', gap: 8 }}>
        <input type={type} step="any" value={a} onChange={(e) => setA(e.target.value)} aria-label="Filter value" />
        {op === 'between' && (
          <input type={type} step="any" value={b} onChange={(e) => setB(e.target.value)} aria-label="Filter value to" />
        )}
      </div>
    );
  };

  return (
    <div className={`menu-bottom__filters${open ? ' menu-bottom__filters--active' : ''}`}>
      <div className="filters">
        <div className="filters__row">
          <div className="filters__col">
            <div className="filters__label-content" />
          </div>
          <div className="filters__col">
            <div>
              <div className="filters__input-row">
                <div className="filters__input-col">
                  <div className="field form__field">
                    <Dropdown
                      value={fieldKey}
                      placeholder={PLACEHOLDER}
                      items={FIELD_DEFS.map((f) => ({ value: f.key, label: f.label }))}
                      onSelect={(k) => {
                        setFieldKey(k);
                        setOp(null);
                        clearValue();
                      }}
                    />
                  </div>
                </div>

                <div className="filters__input-col">
                  <div className="field form__field">
                    <Dropdown<FilterOp>
                      value={op}
                      placeholder={OP_PLACEHOLDER}
                      disabled={!def}
                      items={(def ? opsFor(def.kind) : []).map((o) => ({ value: o, label: OP_LABELS[o] }))}
                      onSelect={(o) => {
                        setOp(o);
                        clearValue();
                      }}
                    />
                  </div>
                </div>

                <div className="filters__input-col">
                  <div className="field form__field">{valueInputs()}</div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="filters__actions">
          <div className="filters__actions-btns">
            <div>
              <button
                type="button"
                className="button button--primary"
                disabled={!cond}
                onClick={() => {
                  if (!cond) return;
                  onAdd(cond);
                  clearValue();
                }}
              >
                <span>Add filter</span>
              </button>
            </div>
            <div>
              <button
                type="button"
                className="button button--secondary"
                onClick={() => {
                  setFieldKey(null);
                  setOp(null);
                  clearValue();
                  onReset();
                }}
              >
                <span>Reset</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
