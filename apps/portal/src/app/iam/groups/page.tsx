'use client';

import Link from 'next/link';
import { useState } from 'react';
import { toast } from 'sonner';

import { ConfirmDialog } from '@/components/confirm-dialog';
import { EmptyState } from '@/components/empty-state';
import { ErrorAlert, errorText } from '@/components/iam/common';
import { PageHeader } from '@/components/page-header';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useCreateGroup, useDeleteGroup, useGroups, useMe } from '@/lib/api';

export default function GroupsPage() {
  const { data: me } = useMe();
  const { data: groups, error, isLoading } = useGroups();
  const createGroup = useCreateGroup();
  const deleteGroup = useDeleteGroup();
  const [name, setName] = useState('');
  const [actionError, setActionError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const canManage = !!me?.can.manageGroups;

  async function act(fn: () => Promise<unknown>, successMessage?: string) {
    setActionError(null);
    try {
      await fn();
      if (successMessage) toast.success(successMessage);
    } catch (e) {
      setActionError(errorText(e));
    }
  }

  return (
    <div className="space-y-4">
      <PageHeader title="Groups" description="Group users to attach policies to all of them at once." />
      <ErrorAlert message={error ? errorText(error) : actionError} />
      {canManage && (
        <form
          className="flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            act(async () => {
              const created = name;
              await createGroup.mutateAsync(created);
              setName('');
              toast.success(`Created group ${created}`);
            });
          }}
        >
          <div className="flex flex-col gap-1">
            <Label htmlFor="new-group">Group name</Label>
            <Input id="new-group" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <Button type="submit" disabled={!name}>
            Create group
          </Button>
        </form>
      )}
      {isLoading && (
        <div className="space-y-2">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      )}
      {groups && groups.length === 0 && <EmptyState title="No groups yet" />}
      {groups && groups.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Members</TableHead>
              {canManage && <TableHead>Actions</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {groups.map((g) => (
              <TableRow key={g.name}>
                <TableCell>
                  <Link href={`/iam/groups/${encodeURIComponent(g.name)}`} className="text-primary hover:underline">
                    {g.name}
                  </Link>
                </TableCell>
                <TableCell>{g.member_count}</TableCell>
                {canManage && (
                  <TableCell>
                    <Button
                      size="sm"
                      variant="destructive"
                      aria-label={`Delete ${g.name}`}
                      onClick={() => setDeleting(g.name)}
                    >
                      Delete
                    </Button>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(o) => {
          if (!o) setDeleting(null);
        }}
        title={`Delete group ${deleting ?? ''}?`}
        description="Members lose the permissions granted by policies attached to this group. This cannot be undone."
        confirmLabel="Delete group"
        destructive
        onConfirm={() => {
          const g = deleting;
          if (g) void act(() => deleteGroup.mutateAsync(g), `Deleted group ${g}`);
        }}
      />
    </div>
  );
}
