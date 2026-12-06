import React from 'react';

import { Avatar, timeAgo } from '@/app/community/community-format';
import type { RequestDetail } from '@/lib/api/queries/requests';
import { AttachmentList } from './attachment-list';

export function RequestConversation({
  request,
  children,
}: {
  request: RequestDetail;
  children?: React.ReactNode;
}) {
  const requestAttachments = request.attachments ?? [];
  const comments = request.comments ?? [];

  return (
    <div className="min-w-0 flex-1">
      <article data-testid="request-body" className="border-b border-[#e9ebed] pb-8">
        <div className="flex items-start gap-3">
          <Avatar username={request.requester_username} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="font-semibold text-[#4db8e8]">{request.requester_name}</span>
              <span className="text-xs text-[#68737d]">{timeAgo(request.created_at)}</span>
            </div>
            <div className="mt-4 whitespace-pre-wrap text-sm text-[#333333]">
              {request.description}
            </div>
            {requestAttachments.length > 0 && (
              <AttachmentList attachments={requestAttachments} className="mt-4" />
            )}
          </div>
        </div>
      </article>

      {comments.length > 0 && (
        <div className="space-y-6 pt-6">
          {comments.map((comment) => (
            <article
              key={comment.id}
              data-testid={`request-comment-${comment.id}`}
              className="border-b border-[#e9ebed] pb-6"
            >
              <div className="flex items-start gap-3">
                <div className="relative">
                  <Avatar username={comment.author_username} />
                  {comment.is_staff && (
                    <span
                      aria-label="Support staff"
                      className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-[#00b0ff]"
                    />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-[#333333]">{comment.author_name}</span>
                    <span className="text-xs text-[#68737d]">{timeAgo(comment.created_at)}</span>
                  </div>
                  <div className="mt-3 whitespace-pre-wrap text-sm text-[#333333]">
                    {comment.body}
                  </div>
                  {comment.attachments && comment.attachments.length > 0 && (
                    <AttachmentList attachments={comment.attachments} className="mt-4" />
                  )}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {children}
    </div>
  );
}
