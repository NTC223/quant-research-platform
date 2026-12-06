import { Paperclip } from 'lucide-react';

import type { components } from '@/lib/api/schema';
import { formatFileSize } from './attachments';

type AttachmentResponse = components['schemas']['AttachmentResponse'];

export function AttachmentList({
  attachments,
  className = '',
}: {
  attachments?: AttachmentResponse[];
  className?: string;
}) {
  if (!attachments || attachments.length === 0) {
    return null;
  }

  return (
    <ul className={`space-y-2 ${className}`}>
      {attachments.map((att) => (
        <li key={att.id} className="flex items-start gap-2 text-sm">
          <Paperclip className="mt-0.5 h-4 w-4 shrink-0 text-[#68737d]" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <div className="font-semibold text-[#333333] break-all">{att.filename}</div>
            <div className="flex items-center gap-1.5 text-xs text-[#68737d]">
              <span>{formatFileSize(att.size_bytes)}</span>
              <span aria-hidden="true">·</span>
              <a
                href={att.url}
                className="text-[#1f73b7] hover:underline"
                download={att.filename}
              >
                Download
              </a>
            </div>
          </div>
        </li>
      ))}
    </ul>
  );
}
