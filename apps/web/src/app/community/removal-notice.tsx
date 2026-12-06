import React from 'react';
import type { components } from '@/lib/api/schema';

export const REMOVAL_REASON_LABELS: Record<string, string> = {
  spam: 'Spam',
  harassment: 'Harassment or abuse',
  inappropriate: 'Inappropriate content',
  private_info: "Shares someone else's private information or alpha",
  off_topic: 'Off-topic or duplicate',
  other: 'Other',
};

export interface RemovalNoticeProps {
  kind: 'post' | 'comment';
  removal?: components['schemas']['RemovalInfo'] | null;
  className?: string;
}

export function getRemovalLabel(removal?: components['schemas']['RemovalInfo'] | null): string {
  if (!removal) return '';
  if (removal.label) return removal.label;
  if (removal.reason && REMOVAL_REASON_LABELS[removal.reason]) {
    return REMOVAL_REASON_LABELS[removal.reason];
  }
  return removal.reason || 'Other';
}

export function RemovalNotice({ kind, removal, className = '' }: RemovalNoticeProps) {
  if (!removal) return null;

  const label = getRemovalLabel(removal);
  const noteSuffix = removal.note ? ` — ${removal.note}` : '';

  if (kind === 'comment') {
    return (
      <div
        className={`mt-2 flex items-start gap-2.5 rounded border border-[#d8dcde] bg-[#f8f9f9] px-3 py-2.5 text-xs text-[#68737d] ${className}`}
      >
        <span>
          This comment was removed for violating our community guidelines: {label}
          {noteSuffix}
        </span>
      </div>
    );
  }

  return (
    <div
      className={`flex items-start gap-2.5 rounded border border-[#d8dcde] bg-[#f8f9f9] p-4 text-sm text-[#68737d] ${className}`}
    >
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="#8c4a00"
        strokeWidth="2"
        className="mt-0.5 shrink-0"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="10" />
        <path d="M12 8v5M12 16h.01" />
      </svg>
      <div>
        <b className="font-semibold text-[#333333]">
          This post was removed for violating our community guidelines: {label}
        </b>
        {noteSuffix}
        <div className="mt-1.5 text-xs text-[#68737d]">
          Only you can see this notice. Voting and comments are closed.
        </div>
      </div>
    </div>
  );
}
