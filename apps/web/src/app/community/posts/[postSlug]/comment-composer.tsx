'use client';

import { useState } from 'react';

import { Avatar } from '@/app/community/community-format';
import { RichTextEditor } from '@/app/community/rich-text-editor';
import { Button } from '@/components/ui/button';

export function CommentComposer({
  username,
  value,
  pending,
  onChange,
  onSubmit,
}: {
  username?: string;
  value: string;
  pending: boolean;
  onChange: (value: string) => void;
  onSubmit: (e: React.FormEvent) => void;
}) {
  const [focused, setFocused] = useState(false);
  const [uploading, setUploading] = useState(false);
  const showSubmit = focused || value !== '';

  return (
    <form onSubmit={onSubmit} className="my-8 flex gap-4">
      {username ? (
        <Avatar username={username} />
      ) : (
        <span className="h-8 w-8 shrink-0 rounded-full bg-[#e9ebed]" aria-hidden="true" />
      )}
      <div className="min-w-0 flex-1">
        <RichTextEditor
          value={value}
          onChange={onChange}
          onFocusChange={setFocused}
          onUploadingChange={setUploading}
          collapsible
          placeholder="Write a comment... (type @username to mention someone)"
          minHeight="180px"
        />
        {showSubmit && (
          <div className="mt-3 flex justify-end">
            <Button type="submit" className="bg-[#00b0ff] px-8 text-white hover:bg-[#0096d9]" disabled={pending || uploading}>
              Submit
            </Button>
          </div>
        )}
      </div>
    </form>
  );
}
