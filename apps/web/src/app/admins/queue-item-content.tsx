import Link from 'next/link';

import type { components } from '@/lib/api/schema';

type QueueItem = components['schemas']['QueueItemResponse'];

export function queueItemHref(item: QueueItem): string {
  const base = `/community/posts/${item.post_id}`;
  return item.kind === 'comment' ? `${base}#comment-${item.id}` : base;
}

export function QueueItemContent({
  item,
  showMeta = true,
}: {
  item: QueueItem;
  showMeta?: boolean;
}) {
  return (
    <>
      {item.kind === 'post' ? (
        <>
          <Link
            href={queueItemHref(item)}
            target="_blank"
            rel="noopener noreferrer"
            className="text-[15px] font-semibold text-[#1f73b7] hover:underline"
          >
            {item.post_title}
          </Link>
          {item.excerpt && (
            <p className="mt-1 line-clamp-2 text-[13px] text-[#333333]">{item.excerpt}</p>
          )}
        </>
      ) : (
        <span className="line-clamp-2 text-xs text-[#333333]">{item.excerpt}</span>
      )}
      {showMeta && (
      <div className="mt-0.5 text-xs text-[#68737d]">
        {item.kind === 'post' ? (
          <>
            {item.author_username} in {item.topic_name}
          </>
        ) : (
          <>
            {item.author_username} on &ldquo;{item.post_title}&rdquo; in {item.topic_name}
          </>
        )}
      </div>
      )}
    </>
  );
}
