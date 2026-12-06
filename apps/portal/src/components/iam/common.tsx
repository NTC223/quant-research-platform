'use client';

import { AlertCircle } from 'lucide-react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function ErrorAlert({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className="flex gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive"
    >
      <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
      <div>{message}</div>
    </div>
  );
}

export function PasswordDialog({
  username,
  password,
  onClose,
}: {
  username: string;
  password: string | null;
  onClose: () => void;
}) {
  const handleCopy = async () => {
    if (!password) return;
    try {
      await navigator.clipboard.writeText(password);
      toast.success('Copied');
    } catch {
      toast.error('Could not copy; select and copy it manually');
    }
  };

  return (
    <Dialog open={password !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Temporary password for {username}</DialogTitle>
          <DialogDescription>
            Shown only once — copy it now. The user must change the password at first login.
          </DialogDescription>
        </DialogHeader>
        <code className="block select-all rounded bg-muted p-3 font-mono text-sm">{password}</code>
        <div className="flex justify-end gap-2 pt-4">
          <Button type="button" variant="outline" onClick={handleCopy}>
            Copy
          </Button>
          <Button onClick={onClose}>I have saved the password</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
