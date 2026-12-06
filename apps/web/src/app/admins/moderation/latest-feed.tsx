'use client';

import Link from 'next/link';
import React from 'react';

import { timeAgo } from '@/app/community/community-format';
import type { components } from '@/lib/api/schema';
import { ExpandableContent } from '../expandable-content';
import { queueItemHref } from '../queue-item-content';

type QueueItem = components['schemas']['QueueItemResponse'];

const itemKey = (i: QueueItem) => `${i.kind}-${i.id}`;

export function LatestFeed({
  items,
  selected,
  onToggle,
  onToggleAll,
  onRemove,
  emptyText = 'Nothing new yet.',
}: {
  items: QueueItem[];
  selected?: Set<string>;
  onToggle?: (key: string) => void;
  onToggleAll?: (checked: boolean) => void;
  onRemove: (item: QueueItem) => void;
  emptyText?: string;
}) {
  if (items.length === 0) {
    return <div className="px-4 py-10 text-center text-xs text-[#68737d]">{emptyText}</div>;
  }
  const selectable = Boolean(selected && onToggle && onToggleAll);
  const allChecked = selectable && items.every((i) => selected!.has(itemKey(i)));

  return (
    <div>
      {selectable && (
        <label className="flex items-center gap-2 border-b border-[#e9ebed] px-4 py-2 text-xs text-[#68737d]">
          <input
            type="checkbox"
            checked={allChecked}
            onChange={(e) => onToggleAll!(e.target.checked)}
            className="accent-[#00b0ff]"
          />
          Select all on this page
        </label>
      )}
      <ul>
        {items.map((item) => {
          const key = itemKey(item);
          const isPost = item.kind === 'post';
          return (
            <li
              key={key}
              className={`flex gap-3 border-b border-[#e9ebed] px-4 py-5 ${
                selected?.has(key) ? 'bg-[#fff8f8]' : 'hover:bg-[#fafbfb]'
              }`}
            >
              {selectable && (
                <input
                  type="checkbox"
                  aria-label={`Select ${item.kind} ${item.id}`}
                  checked={selected!.has(key)}
                  onChange={() => onToggle!(key)}
                  className="mt-1 shrink-0 accent-[#00b0ff]"
                />
              )}
              <div className="min-w-0 flex-1">
                <div className="mb-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[#68737d]">
                  <span
                    className={`inline-block rounded-[10px] px-2 py-0.5 text-[11px] font-semibold ${
                      isPost ? 'bg-[#e3f4fd] text-[#144a75]' : 'bg-[#f1ecfb] text-[#4a3a7a]'
                    }`}
                  >
                    {isPost ? 'Post' : 'Comment'}
                  </span>
                  <b className="break-all font-semibold text-[#333333]">{item.author_username}</b>
                  <span>in {item.topic_name}</span>
                  <span>· {timeAgo(item.created_at)}</span>
                </div>

                {isPost ? (
                  <Link
                    href={queueItemHref(item)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mb-3 block text-[15px] font-semibold leading-snug text-[#1f73b7] hover:underline"
                  >
                    {item.post_title}
                  </Link>
                ) : (
                  <div className="mb-2.5 text-xs text-[#68737d]">
                    on{' '}
                    <Link
                      href={queueItemHref(item)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-medium text-[#1f73b7] hover:underline"
                    >
                      &ldquo;{item.post_title}&rdquo;
                    </Link>
                  </div>
                )}
                <ExpandableContent text={item.body ?? item.excerpt} lines={isPost ? 5 : 4} />
              </div>

              <div className="flex shrink-0 items-start gap-1.5">
                <button
                  type="button"
                  onClick={() => onRemove(item)}
                  className="inline-flex items-center rounded border border-[#e9b6bb] bg-white px-2.5 py-1 text-xs font-medium text-[#cc3340] hover:bg-[#fbe9eb]"
                >
                  Remove
                </button>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
