'use client';

import React, { useRef, useState } from 'react';

import { Avatar } from '@/app/community/community-format';
import { Button } from '@/components/ui/button';
import { useAdminMe } from '@/lib/api/queries/admins';
import { useAddRequestComment } from '@/lib/api/queries/requests';
import type { components } from '@/lib/api/schema';
import { useCurrentUser } from '@/lib/use-current-user';
import { AddFilesField } from './add-files-field';
import type { RequestStatus } from './request-constants';

type RequestDetail = components['schemas']['RequestDetail'];

export function RequestComposer({ request }: { request: RequestDetail }) {
  const { user: currentUser } = useCurrentUser();
  const { data: adminMe } = useAdminMe({ enabled: Boolean(currentUser), retry: false });
  const [isExpanded, setIsExpanded] = useState(false);
  const [body, setBody] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [status, setStatus] = useState<RequestStatus>('awaiting_reply');
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const addCommentMutation = useAddRequestComment(request.id);

  const isStaff = Boolean(
    adminMe && currentUser && currentUser.id !== request.requester_id,
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = body.trim();
    if (!trimmed || submittingRef.current) return;

    submittingRef.current = true;
    setIsSubmitting(true);
    setError(null);

    try {
      await addCommentMutation.mutateAsync({
        values: {
          body: trimmed,
          status: isStaff ? status : undefined,
        },
        files,
      });
      setBody('');
      setFiles([]);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'An error occurred');
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <div className="mt-8 flex items-start gap-4">
      {currentUser?.username ? (
        <Avatar username={currentUser.username} />
      ) : (
        <span className="h-8 w-8 shrink-0 rounded-full bg-[#e9ebed]" aria-hidden="true" />
      )}

      <div className="min-w-0 flex-1">
        {!isExpanded ? (
          <input
            type="text"
            placeholder="Add to conversation"
            onFocus={() => setIsExpanded(true)}
            className="w-full rounded border border-[#d8dcde] bg-white px-3 py-2 text-sm text-[#333333] placeholder:text-[#68737d] focus:border-[#00b0ff] focus:outline-none cursor-pointer"
          />
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <textarea
              ref={textareaRef}
              aria-label="Add to conversation"
              placeholder="Add to conversation"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              rows={5}
              className="w-full rounded border border-[#d8dcde] bg-white p-3 text-sm text-[#333333] placeholder:text-[#68737d] focus:border-[#00b0ff] focus:outline-none"
              autoFocus
            />

            <AddFilesField files={files} onChange={setFiles} />

            {error && (
              <div role="alert" className="text-sm text-red-600">
                {error}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-4 pt-2">
              {isStaff ? (
                <div className="flex items-center gap-2">
                  <label htmlFor="submit-as" className="text-sm font-medium text-[#333333]">
                    Submit as
                  </label>
                  <select
                    id="submit-as"
                    value={status}
                    onChange={(e) => setStatus(e.target.value as RequestStatus)}
                    className="h-9 rounded border border-[#d8dcde] bg-white px-3 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
                  >
                    <option value="open">Open</option>
                    <option value="awaiting_reply">Awaiting your reply</option>
                    <option value="solved">Solved</option>
                  </select>
                </div>
              ) : (
                <div />
              )}

              <Button
                type="submit"
                disabled={!body.trim() || isSubmitting}
                className="min-w-[100px] bg-[#00b0ff] text-white hover:bg-[#0096d9]"
              >
                Submit
              </Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
