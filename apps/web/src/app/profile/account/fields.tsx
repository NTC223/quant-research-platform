'use client';

import React, { useId } from 'react';

import { phoneGhost, sanitizeVnPhone } from './phone-vn';

const LABEL = 'mb-1 block text-sm font-semibold text-[#333]';
const CONTROL =
  'w-full rounded-sm border border-[#42a5f5] bg-white px-2 py-2 text-sm text-[#333] focus:outline-none focus:ring-1 focus:ring-[#1e88e5]';

export function TextField({
  label, value, onChange, required, type = 'text', hint,
}: {
  label: string; value: string; onChange: (v: string) => void;
  required?: boolean; type?: string; hint?: string;
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className={LABEL}>
        {label}
        {required && <sup>*</sup>}
      </label>
      <input id={id} type={type} value={value} onChange={(e) => onChange(e.target.value)} className={CONTROL} />
      {hint && <p className="mt-1 text-[11px] text-[#777]">{hint}</p>}
    </div>
  );
}

export function SelectField({
  label, value, onChange, options, required,
}: {
  label: string; value: string; onChange: (v: string) => void;
  options: readonly { value: string; label: string }[]; required?: boolean;
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className={LABEL}>
        {label}
        {required && <sup>*</sup>}
      </label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={CONTROL}>
        <option value="">-</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

export function YesNo({
  legend, value, onChange, hint,
}: {
  legend: string; value: boolean | null; onChange: (v: boolean) => void; hint?: string;
}) {
  const name = useId();
  return (
    <fieldset>
      <legend className="mb-1 text-sm text-[#333]">{legend}</legend>
      <div className="flex gap-6 text-sm text-[#555]">
        <label className="flex items-center gap-1">
          <input type="radio" name={name} checked={value === true} onChange={() => onChange(true)} />
          Yes
        </label>
        <label className="flex items-center gap-1">
          <input type="radio" name={name} checked={value === false} onChange={() => onChange(false)} />
          No
        </label>
      </div>
      {hint && <p className="mt-1 text-[11px] text-[#777]">{hint}</p>}
    </fieldset>
  );
}

export const orNull = (s: string): string | null => (s.trim() === '' ? null : s.trim());

export const numberOrNull = (s: string): number | null => {
  if (s.trim() === '') return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
};


export function PhoneField({
  label, value, onChange, required, hint,
}: {
  label: string; value: string; onChange: (v: string) => void; required?: boolean; hint?: string;
}) {
  const id = useId();
  const ghost = phoneGhost(value);
  return (
    <div>
      <label htmlFor={id} className={LABEL}>
        {label}
        {required && <sup>*</sup>}
      </label>
      <div className="relative">
        {ghost && (
          <div
            aria-hidden="true"
            className={`${CONTROL} pointer-events-none absolute inset-0 border-transparent`}
          >
            <span className="invisible">{value}</span>
            <span className="text-[#bbb]">{ghost}</span>
          </div>
        )}
        <input
          id={id}
          type="tel"
          inputMode="numeric"
          autoComplete="tel"
          value={value}
          placeholder="0912345678 or +84912345678"
          onChange={(e) => onChange(sanitizeVnPhone(e.target.value))}
          className={`${CONTROL} relative bg-transparent`}
        />
      </div>
      {hint && <p className="mt-1 text-[11px] text-[#777]">{hint}</p>}
    </div>
  );
}
