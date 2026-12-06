'use client';

import { useEffect, useRef, useState } from 'react';

import { type FilterCond, parseQuickFilter } from './alpha-filter-model';

export function QuickFilterInput({
  field,
  placeholder,
  value,
  onChange,
  className = 'table__input',
}: {
  field: string;
  placeholder: string;
  value: FilterCond | null;
  onChange: (cond: FilterCond | null) => void;
  className?: string;
}) {
  const [text, setText] = useState('');
  const first = useRef(true);

  useEffect(() => {
    if (value === null && !parseQuickFilter(field, text)) return;
    if (value === null) setText('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    const t = setTimeout(() => onChange(parseQuickFilter(field, text)), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, field]);

  return (
    <div>
      <input
        placeholder={placeholder}
        className={className}
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label={`${field} filter`}
      />
    </div>
  );
}

export function MultiSelectFilter({
  id,
  label,
  options,
  value,
  onChange,
}: {
  id: string;
  label: string;
  options: string[];
  value: string[];
  onChange: (next: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<string[]>(value);
  const [query, setQuery] = useState('');
  const boxRef = useRef<HTMLDivElement>(null);

  const openPanel = () => {
    setDraft(value);
    setQuery('');
    setOpen(true);
  };

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  const toggle = (opt: string) =>
    setDraft((d) => (d.includes(opt) ? d.filter((v) => v !== opt) : [...d, opt]));
  const shown = value.length === 0 ? 'Select' : value.length === 1 ? value[0] : `${value.length} selected`;
  const q = query.trim().toLowerCase();
  const visible = options.filter((o) => !q || o.toLowerCase().includes(q));

  const btn = {
    border: 0,
    borderRadius: 3,
    padding: '4px 12px',
    fontSize: 11,
    fontWeight: 700,
    cursor: 'pointer',
    color: '#fff',
  } as const;

  return (
    <div className="multi-select-filters multi-select-filters--compact" ref={boxRef} style={{ position: 'relative' }}>
      <div
        aria-label={`${label}: ${shown}`}
        aria-expanded={open}
        className={`multi-select-filters__trigger${value.length === 0 ? ' multi-select-filters__trigger--placeholder' : ''}`}
        id={id}
        role="button"
        tabIndex={0}
        onClick={() => (open ? setOpen(false) : openPanel())}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            if (open) setOpen(false);
            else openPanel();
          }
        }}
      >
        <span className="multi-select-filters__trigger-label">{shown}</span>
        <span aria-hidden="true" className="multi-select-filters__caret" />
      </div>
      {open && (
        <div
          role="dialog"
          aria-label={`${label} options`}
          style={{
            position: 'absolute', top: '100%', left: 0, width: 210, zIndex: 50, marginTop: 2,
            background: '#fff', color: '#333', border: '1px solid #d8dcde', borderRadius: 4,
            boxShadow: '0 4px 12px rgba(0,0,0,.2)', padding: 8, textAlign: 'left', fontSize: 12,
            fontFamily: 'inherit', fontWeight: 400,
          }}
        >
          <input
            autoFocus
            placeholder={`Search ${label.toLowerCase()}...`}
            aria-label={`Search ${label.toLowerCase()}`}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            style={{
              width: '100%', boxSizing: 'border-box', height: 28, padding: '0 8px', fontSize: 12,
              border: '1px solid #2185d0', borderRadius: 3, outline: 'none', color: '#333', background: '#fff',
            }}
          />
          <div role="listbox" style={{ maxHeight: 180, overflowY: 'auto', margin: '6px 0' }}>
            {visible.length === 0 && <div style={{ padding: '6px 4px', color: '#68737d' }}>No options</div>}
            {visible.map((opt) => (
              <label
                key={opt}
                style={{
                  display: 'flex', gap: 8, alignItems: 'center', justifyContent: 'flex-start', padding: '4px',
                  cursor: 'pointer', textAlign: 'left', fontWeight: 400, fontSize: 12, fontFamily: 'inherit',
                }}
              >
                <input
                  type="checkbox"
                  checked={draft.includes(opt)}
                  onChange={() => toggle(opt)}
                  style={{ width: 14, height: 14, margin: 0, flex: 'none' }}
                />
                <span style={{ fontWeight: 400 }}>{opt}</span>
              </label>
            ))}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderTop: '1px solid #e5e8ea', paddingTop: 8 }}>
            <span style={{ color: '#58677a' }}>{draft.length} selected</span>
            <span style={{ display: 'flex', gap: 6 }}>
              <button type="button" style={{ ...btn, background: '#8a949c' }} onClick={() => setDraft([])}>
                Clear
              </button>
              <button
                type="button"
                style={{ ...btn, background: '#2185d0' }}
                onClick={() => {
                  onChange(draft);
                  setOpen(false);
                }}
              >
                Apply
              </button>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
