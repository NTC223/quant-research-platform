'use client';

import React, { useEffect, useRef } from 'react';

type Kind = 'start' | 'end' | 'window';

const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));

export function RangeSlider({
  length, value, onChange, onReset,
}: {
  length: number;
  value: [number, number];
  onChange: (start: number, end: number) => void;
  onReset: () => void;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const stopDragRef = useRef<(() => void) | null>(null);
  const [start, end] = value;

  useEffect(() => () => stopDragRef.current?.(), []);

  function begin(kind: Kind, e: React.MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || length <= 0) return;
    const { clientX: x0 } = e;
    const [s0, e0] = value;
    let last: [number, number] = [s0, e0];

    const move = (ev: MouseEvent) => {
      const fraction = (ev.clientX - rect.left) / rect.width;
      let next: [number, number];
      if (kind === 'start') {
        next = [clamp(Math.round(fraction * length), 0, e0), e0];
      } else if (kind === 'end') {
        next = [s0, clamp(Math.round(fraction * length) - 1, s0, length - 1)];
      } else {
        const width = e0 - s0 + 1;
        const shifted = clamp(s0 + Math.round(((ev.clientX - x0) / rect.width) * length), 0, length - width);
        next = [shifted, shifted + width - 1];
      }
      if (next[0] !== last[0] || next[1] !== last[1]) {
        last = next;
        onChange(next[0], next[1]);
      }
    };
    const stop = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', stop);
      stopDragRef.current = null;
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', stop);
    stopDragRef.current = stop;
  }

  function onKey(kind: 'start' | 'end', e: React.KeyboardEvent) {
    const step = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0;
    if (step === 0) return;
    e.preventDefault();
    if (kind === 'start') {
      const next = clamp(start + step, 0, end);
      if (next !== start) onChange(next, end);
    } else {
      const next = clamp(end + step, start, length - 1);
      if (next !== end) onChange(start, next);
    }
  }

  const pct = (n: number) => `${(n / Math.max(1, length)) * 100}%`;
  const handle =
    'absolute top-1/2 h-[18px] w-[10px] -translate-y-1/2 cursor-ew-resize rounded-sm bg-[#78909c] focus:outline-none focus:ring-2 focus:ring-[#1e88e5]';

  return (
    <div className="flex items-center gap-2">
      <div ref={trackRef} data-testid="range-track" className="relative h-[14px] flex-1 rounded-full bg-[#e8edf2]">
        <div
          data-testid="range-window"
          onMouseDown={(e) => begin('window', e)}
          className="absolute inset-y-0 cursor-grab rounded-full bg-[#90a4ae]"
          style={{ left: pct(start), width: pct(end - start + 1) }}
        >
          <div
            role="slider"
            tabIndex={0}
            aria-label="Range start"
            aria-valuemin={0}
            aria-valuemax={Math.max(0, length - 1)}
            aria-valuenow={start}
            onMouseDown={(e) => begin('start', e)}
            onKeyDown={(e) => onKey('start', e)}
            className={`${handle} -left-[5px]`}
          />
          <div
            role="slider"
            tabIndex={0}
            aria-label="Range end"
            aria-valuemin={0}
            aria-valuemax={Math.max(0, length - 1)}
            aria-valuenow={end}
            onMouseDown={(e) => begin('end', e)}
            onKeyDown={(e) => onKey('end', e)}
            className={`${handle} -right-[5px]`}
          />
        </div>
      </div>
      <button
        type="button"
        aria-label="Reset zoom"
        onClick={onReset}
        className="flex h-[22px] w-[22px] items-center justify-center rounded-sm bg-[#1e88e5] text-white"
      >
        <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="6.5" cy="6.5" r="4.5" />
          <path d="M10 10l4.5 4.5M4.5 6.5h4" />
        </svg>
      </button>
    </div>
  );
}
