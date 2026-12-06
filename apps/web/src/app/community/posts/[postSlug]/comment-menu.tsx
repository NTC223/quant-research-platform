'use client';

import { useState } from 'react';
import { Settings } from 'lucide-react';

import { COMMUNITY_PORTAL_CLASS } from '@/app/community/community-font';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export function CommentMenu({
  path = '',
  ariaLabel = 'Comment options',
  showPermalink = true,
  canManage,
  deleting,
  onEdit,
  onDelete,
}: {
  path?: string;
  ariaLabel?: string;
  showPermalink?: boolean;
  canManage: boolean;
  deleting: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const [permalinkOpen, setPermalinkOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const url = typeof window === 'undefined' ? path : `${window.location.origin}${path}`;

  const copy = async () => {
    await navigator.clipboard?.writeText(url);
    setCopied(true);
  };

  return (
    <>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger
          aria-label={ariaLabel}
          className="text-[#333333] hover:text-black focus:outline-none"
        >
          <Settings className="h-4 w-4" aria-hidden="true" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className={`min-w-[140px] border-0 bg-white py-2 shadow-lg ${COMMUNITY_PORTAL_CLASS}`}>
          {canManage && (
            <DropdownMenuItem onSelect={onEdit} className="cursor-pointer px-4 py-2 text-sm text-[#333333] focus:bg-[#f8f9f9]">
              Edit
            </DropdownMenuItem>
          )}
          {canManage && (
            <DropdownMenuItem
              disabled={deleting}
              onSelect={onDelete}
              className="cursor-pointer px-4 py-2 text-sm text-[#333333] focus:bg-[#f8f9f9]"
            >
              Delete
            </DropdownMenuItem>
          )}
          {showPermalink && (
            <DropdownMenuItem
              onSelect={() => {
                setCopied(false);
                setPermalinkOpen(true);
              }}
              className="cursor-pointer px-4 py-2 text-sm text-[#333333] focus:bg-[#f8f9f9]"
            >
              Permalink
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={permalinkOpen} onOpenChange={setPermalinkOpen}>
        <DialogContent className={`bg-white text-[#333333] ${COMMUNITY_PORTAL_CLASS}`}>
          <DialogHeader>
            <DialogTitle className="text-[#333333]">Permalink</DialogTitle>
            <DialogDescription className="sr-only">Link to this comment</DialogDescription>
          </DialogHeader>
          <input
            readOnly
            value={url}
            onFocus={(e) => e.currentTarget.select()}
            className="w-full rounded-md border border-[#d8dcde] bg-white px-3 py-2 text-sm text-[#333333]"
          />
          <div className="flex items-center gap-3">
            <Button
              variant="outline"
              size="sm"
              className="border-[#d8dcde] bg-white text-[#333333] hover:bg-[#f8f9f9]"
              onClick={copy}
            >
              Copy
            </Button>
            {copied && <span className="text-xs text-[#68737d]">Copied</span>}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
