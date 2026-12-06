'use client';

import { useEffect, useRef, useState } from 'react';

export function useDomDropdown<T extends HTMLElement, M extends HTMLElement = HTMLDivElement>() {
  const [open, setOpen] = useState(false);
  const ref = useRef<T>(null);
  const menuRef = useRef<M>(null);

  useEffect(() => {
    if (!open) return;
    const onOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (ref.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, [open]);

  return { open, setOpen, toggle: () => setOpen((v) => !v), ref, menuRef };
}
