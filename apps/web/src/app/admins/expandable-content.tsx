'use client';

import React, { useLayoutEffect, useRef, useState } from 'react';

import { CommunityMarkdown } from '@/app/community/community-markdown';

export function ExpandableContent({
  text,
  lines = 3,
  className = '',
}: {
  text: string;
  lines?: number;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const maxHeight = `${lines * 1.6}em`;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setOverflows(el.scrollHeight > el.clientHeight + 2 || text.includes('!['));
  }, [text, lines]);

  return (
    <div className={className}>
      <div
        ref={ref}
        style={open ? { maxHeight: '480px', overflowY: 'auto' } : { maxHeight, overflow: 'hidden' }}
        className={`break-words text-[13px] leading-[1.6] text-[#333333] [&_img]:max-h-[320px] [&_img]:max-w-full [&>*:first-child]:mt-0 ${
          open ? '[&_p]:my-2' : '[&_p]:my-0 [&_p+p]:mt-[1.6em]'
        }`}
      >
        <CommunityMarkdown>{text}</CommunityMarkdown>
      </div>
      {(overflows || open) && (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="mt-1 text-xs font-medium text-[#1f73b7] hover:underline"
        >
          {open ? 'Show less' : 'Show more'}
        </button>
      )}
    </div>
  );
}
