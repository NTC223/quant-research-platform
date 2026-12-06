'use client';

import Link from 'next/link';
import { useState } from 'react';

import { ErrorAlert } from '@/components/iam/common';
import { RowActions } from '@/components/iam/row-actions';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { NewUser, UserSummary } from '@/lib/api';

export function CreateUserDialog({
  open,
  onOpenChange,
  onCreate,
  error,
  pending,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreate: (u: NewUser) => void;
  error: string | null;
  pending: boolean;
}) {
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const ready = username && email && firstName && lastName;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create user</DialogTitle>
          <DialogDescription>The new user gets a temporary password, shown once after creation.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <Label htmlFor="new-user-username">Username</Label>
            <Input id="new-user-username" value={username} onChange={(e) => setUsername(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="new-user-email">Email</Label>
            <Input id="new-user-email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="new-user-last">Family name</Label>
            <Input
              id="new-user-last"
              autoComplete="family-name"
              value={lastName}
              onChange={(e) => setLastName(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="new-user-first">Given name</Label>
            <Input
              id="new-user-first"
              autoComplete="given-name"
              value={firstName}
              onChange={(e) => setFirstName(e.target.value)}
            />
          </div>
          <ErrorAlert message={error} />
          <Button
            disabled={pending || !ready}
            onClick={() =>
              onCreate({ username, email, first_name: firstName, last_name: lastName })
            }
          >
            Create
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function UserTable({
  users,
  canManage,
  onToggleEnabled,
  onResetPassword,
  onDelete,
}: {
  users: UserSummary[];
  canManage: boolean;
  onToggleEnabled: (u: UserSummary) => void;
  onResetPassword: (u: UserSummary) => void;
  onDelete: (u: UserSummary) => void;
}) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Username</TableHead>
          <TableHead>Email</TableHead>
          <TableHead>Full name</TableHead>
          <TableHead>Status</TableHead>
          {canManage && <TableHead>Actions</TableHead>}
        </TableRow>
      </TableHeader>
      <TableBody>
        {users.map((u) => (
          <TableRow key={u.id}>
            <TableCell>
              <Link href={`/iam/users/${encodeURIComponent(u.id)}`} className="text-primary hover:underline">
                {u.username}
              </Link>
            </TableCell>
            <TableCell>{u.email}</TableCell>
            <TableCell>{`${u.last_name} ${u.first_name}`.trim()}</TableCell>
            <TableCell>
              <Badge variant={u.enabled ? 'success' : 'warning'}>
                {u.enabled ? 'Enabled' : 'Disabled'}
              </Badge>
            </TableCell>
            {canManage && (
              <TableCell>
                <RowActions
                  label={`Actions for ${u.username}`}
                  items={[
                    {
                      label: `${u.enabled ? 'Disable' : 'Enable'} ${u.username}`,
                      onSelect: () => onToggleEnabled(u),
                    },
                    {
                      label: `Reset password for ${u.username}`,
                      onSelect: () => onResetPassword(u),
                    },
                    {
                      label: `Delete ${u.username}`,
                      onSelect: () => onDelete(u),
                      destructive: true,
                    },
                  ]}
                />
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
