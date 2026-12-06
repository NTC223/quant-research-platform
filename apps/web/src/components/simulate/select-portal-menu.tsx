'use client';

import { useEffect, useState, type CSSProperties, type RefObject } from 'react';
import { createPortal } from 'react-dom';

export interface SelectPortalOption {
  value: string;
  label: string;
}

export function SelectPortalMenu({
  open,
  anchorRef,
  menuRef,
  options,
  selectedValue,
  onSelect,
  contentClassName,
}: {
  open: boolean;
  anchorRef: RefObject<HTMLElement>;
  menuRef: RefObject<HTMLDivElement>;
  options: SelectPortalOption[];
  selectedValue: string;
  onSelect: (value: string) => void;
  contentClassName?: string;
}) {
  const [style, setStyle] = useState<CSSProperties>({ position: 'absolute', top: -9999, left: -9999 });

  useEffect(() => {
    if (!open || !anchorRef.current) return;
    const r = anchorRef.current.getBoundingClientRect();
    setStyle({
      position: 'absolute',
      left: r.left + window.scrollX,
      top: r.bottom + window.scrollY,
      minWidth: r.width,
    });
  }, [open, anchorRef]);

  if (!open || typeof document === 'undefined') return null;

  return createPortal(
    <div
      ref={menuRef}
      className={contentClassName ? `select-portal__content ${contentClassName}` : 'select-portal__content'}
      style={style}
    >
      <ul className="select-portal__list">
        {options.map((opt) => (
          <li
            key={opt.value}
            role="option"
            aria-selected={opt.value === selectedValue}
            className={`select-portal__item${opt.value === selectedValue ? ' select-portal__item--selected' : ''}`}
            onClick={() => onSelect(opt.value)}
          >
            {opt.label}
          </li>
        ))}
      </ul>
    </div>,
    document.body,
  );
}
