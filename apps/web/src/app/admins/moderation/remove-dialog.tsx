import { COMMUNITY_PORTAL_CLASS } from '@/app/community/community-font';
import React, { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  useRemovalReasons,
  useRemoveContent,
  type RemovalReason,
} from '@/lib/api/queries/admins';
import { queryKeys } from '@/lib/query-keys';

const DEFAULT_REASONS: { value: RemovalReason; label: string }[] = [
  { value: 'spam', label: 'Spam' },
  { value: 'harassment', label: 'Harassment or abuse' },
  { value: 'inappropriate', label: 'Inappropriate content' },
  { value: 'private_info', label: "Shares someone else's private information or alpha" },
  { value: 'off_topic', label: 'Off-topic or duplicate' },
  { value: 'other', label: 'Other' },
];

export interface RemoveTarget {
  kind: 'post' | 'comment';
  id: number;
}

export interface RemoveDialogProps {
  target?: RemoveTarget | null;
  targets?: RemoveTarget[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSuccess?: () => void;
}

export function RemoveDialog({ target, targets, open, onOpenChange, onSuccess }: RemoveDialogProps) {
  const list: RemoveTarget[] = targets ?? (target ? [target] : []);
  const [selectedReason, setSelectedReason] = useState<RemovalReason | ''>('');
  const [note, setNote] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const { data: reasonsData } = useRemovalReasons();
  const removeMutation = useRemoveContent();

  const reasons = (reasonsData && reasonsData.length > 0 ? reasonsData : DEFAULT_REASONS) as {
    value: RemovalReason;
    label: string;
  }[];

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen) {
      setSelectedReason('');
      setNote('');
      setErrorMessage(null);
    }
    onOpenChange(nextOpen);
  };

  const isOther = selectedReason === 'other';
  const isConfirmDisabled =
    !selectedReason || (isOther && !note.trim()) || removeMutation.isPending;

  const queryClient = useQueryClient();

  const handleConfirm = async () => {
    if (list.length === 0 || !selectedReason) return;
    setErrorMessage(null);

    let failed = 0;
    for (const t of list) {
      try {
        await removeMutation.mutateAsync({
          kind: t.kind,
          id: t.id,
          reason: selectedReason,
          note: note.trim() || null,
        });
      } catch {
        failed += 1;
      }
    }
    void queryClient.invalidateQueries({ queryKey: queryKeys.admins.moderationQueueAll() });
    void queryClient.invalidateQueries({ queryKey: queryKeys.admins.removedContentAll() });
    if (failed === 0) {
      handleOpenChange(false);
      onSuccess?.();
    } else {
      setErrorMessage(
        failed === list.length
          ? list.length === 1
            ? 'This content was already removed.'
            : 'None could be removed. They may already be removed by someone else.'
          : `${failed} of ${list.length} could not be removed (already removed?). The rest were removed.`,
      );
    }
  };

  if (list.length === 0) return null;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className={`max-w-[460px] rounded-md border border-[#d8dcde] bg-white p-[22px_24px] text-[#333333] shadow-[0_10px_40px_rgba(0,0,0,0.2)] ${COMMUNITY_PORTAL_CLASS}`}>
        <DialogHeader className="p-0 pb-1">
          <DialogTitle className="text-[17px] font-semibold text-[#333333]">
            {list.length === 1 ? `Remove this ${list[0].kind}?` : `Remove ${list.length} items?`}
          </DialogTitle>
        </DialogHeader>

        <p className="mb-2.5 text-[13px] text-[#68737d]">
          The author will see the reason. Other people won&apos;t see {list.length === 1 ? `the ${list[0].kind}` : 'them'} anymore. A
          team lead can restore it.
        </p>

        {errorMessage && (
          <div className="mb-3 rounded border border-[#e9b6bb] bg-[#fbe9eb] px-3 py-2 text-xs text-[#cc3340]">
            {errorMessage}
          </div>
        )}

        <div className="space-y-1">
          {reasons.map((r) => (
            <label
              key={r.value}
              className="flex cursor-pointer items-start gap-2.5 py-1 text-[13px] text-[#333333]"
            >
              <input
                type="radio"
                name="removal-reason"
                value={r.value}
                checked={selectedReason === r.value}
                onChange={() => {
                  setSelectedReason(r.value);
                  setErrorMessage(null);
                }}
                className="mt-0.5 accent-[#00b0ff]"
              />
              <span>{r.label}</span>
            </label>
          ))}
        </div>

        <div className="mt-3">
          <label className="mb-1 block text-xs font-semibold text-[#333333]">
            Note{' '}
            <span className="font-normal text-[#68737d]">
              {isOther ? '(required for "Other")' : '(optional)'}
            </span>
          </label>
          <textarea
            rows={3}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
              setErrorMessage(null);
            }}
            placeholder="Shown to the author after the reason"
            className="w-full resize-y rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-[13px] text-[#333333] focus:border-[#00b0ff] focus:outline-none"
          />
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => handleOpenChange(false)}
            className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={isConfirmDisabled}
            onClick={handleConfirm}
            className="inline-flex items-center rounded border border-[#cc3340] bg-[#cc3340] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#b32b36] disabled:cursor-not-allowed disabled:opacity-45"
          >
            {removeMutation.isPending ? 'Removing…' : list.length > 1 ? `Remove ${list.length}` : 'Remove'}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
