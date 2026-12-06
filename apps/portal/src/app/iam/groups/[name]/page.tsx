'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { toast } from 'sonner';

import { ConfirmDialog } from '@/components/confirm-dialog';
import { EmptyState } from '@/components/empty-state';
import { ErrorAlert, errorText } from '@/components/iam/common';
import { PageHeader } from '@/components/page-header';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { NativeSelect } from '@/components/ui/native-select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useAttachment, useGroup, useMe, usePolicies, useUserGroup, useUsers } from '@/lib/api';

export default function GroupDetailPage() {
  const params = useParams<{ name: string }>();
  const name = decodeURIComponent(params.name);
  const { data: me } = useMe();
  const { data: group, error, isLoading } = useGroup(name);
  const { data: users } = useUsers();
  const { data: policies } = usePolicies();
  const userGroup = useUserGroup();
  const attachment = useAttachment();
  const [pickUser, setPickUser] = useState('');
  const [pickPolicy, setPickPolicy] = useState('');
  const [actionError, setActionError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<{ id: string; username: string } | null>(null);
  const canUsers = !!me?.can.manageUsers;
  const canPolicies = !!me?.can.managePolicies;

  async function act(fn: () => Promise<unknown>, successMessage?: string) {
    setActionError(null);
    try {
      await fn();
      if (successMessage) toast.success(successMessage);
    } catch (e) {
      setActionError(errorText(e));
    }
  }

  const memberIds = new Set((group?.members ?? []).map((m) => m.id));
  const addableUsers = (users ?? []).filter((u) => !memberIds.has(u.id));
  const addablePolicies = (policies ?? []).filter((p) => !group?.policies.includes(p.name));

  return (
    <div className="space-y-6">
      <ErrorAlert message={error ? errorText(error) : null} />
      {isLoading && (
        <div className="space-y-3" aria-busy="true">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      )}
      {group && (
        <>
          <PageHeader title={group.name} />
          <ErrorAlert message={actionError} />

          <section className="space-y-2">
            <h2 className="font-medium">Members</h2>
            {group.members.length === 0 && (
              <EmptyState
                title="This group has no members"
                description="Add users so they receive the policies attached to this group."
              />
            )}
            {group.members.length > 0 && (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Username</TableHead>
                    <TableHead>Email</TableHead>
                    {canUsers && <TableHead>Actions</TableHead>}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {group.members.map((m) => (
                    <TableRow key={m.id}>
                      <TableCell>
                        <Link href={`/iam/users/${encodeURIComponent(m.id)}`} className="text-primary hover:underline">
                          {m.username}
                        </Link>
                      </TableCell>
                      <TableCell>{m.email}</TableCell>
                      {canUsers && (
                        <TableCell>
                          <Button
                            size="sm"
                            variant="destructive"
                            aria-label="Remove from group"
                            onClick={() => setRemoving({ id: m.id, username: m.username })}
                          >
                            Remove from group
                          </Button>
                        </TableCell>
                      )}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
            {canUsers && (
              <div className="flex items-center gap-2">
                <NativeSelect
                  aria-label="Add member"
                  value={pickUser}
                  onChange={(e) => setPickUser(e.target.value)}
                >
                  <option value="">-- Select user --</option>
                  {addableUsers.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.username}
                    </option>
                  ))}
                </NativeSelect>
                <Button
                  size="sm"
                  disabled={!pickUser}
                  onClick={() =>
                    act(async () => {
                      const added = addableUsers.find((u) => u.id === pickUser)?.username ?? pickUser;
                      await userGroup.mutateAsync({ id: pickUser, group: name, member: true });
                      setPickUser('');
                      toast.success(`Added ${added} to group`);
                    })
                  }
                >
                  Add
                </Button>
              </div>
            )}
          </section>

          <section className="space-y-2">
            <h2 className="font-medium">Policy</h2>
            <div className="flex flex-wrap gap-2">
              {group.policies.length === 0 && <EmptyState title="No policies attached to this group" />}
              {group.policies.map((p) => (
                <Badge key={p} variant="outline" className="gap-2">
                  <Link href={`/iam/policies/${encodeURIComponent(p)}`}>{p}</Link>
                  {canPolicies && (
                    <button
                      aria-label={`Detach ${p}`}
                      onClick={() =>
                        act(
                          () =>
                            attachment.mutateAsync({
                              attach: false,
                              policy: p,
                              principal_type: 'group',
                              principal_id: name,
                            }),
                          `Detached ${p}`
                        )
                      }
                    >
                      Detach
                    </button>
                  )}
                </Badge>
              ))}
            </div>
            {canPolicies && (
              <div className="flex items-center gap-2">
                <NativeSelect
                  aria-label="Attach policy"
                  value={pickPolicy}
                  onChange={(e) => setPickPolicy(e.target.value)}
                >
                  <option value="">-- Select policy --</option>
                  {addablePolicies.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name}
                    </option>
                  ))}
                </NativeSelect>
                <Button
                  size="sm"
                  disabled={!pickPolicy}
                  onClick={() =>
                    act(async () => {
                      const attached = pickPolicy;
                      await attachment.mutateAsync({
                        attach: true,
                        policy: attached,
                        principal_type: 'group',
                        principal_id: name,
                      });
                      setPickPolicy('');
                      toast.success(`Attached ${attached}`);
                    })
                  }
                >
                  Attach
                </Button>
              </div>
            )}
          </section>
          <ConfirmDialog
            open={removing !== null}
            onOpenChange={(o) => {
              if (!o) setRemoving(null);
            }}
            title={`Remove ${removing?.username ?? ''} from ${name}?`}
            description={`${removing?.username ?? ''} loses the permissions granted by policies attached to this group.`}
            confirmLabel="Remove from group"
            destructive
            onConfirm={() => {
              const m = removing;
              if (m)
                void act(
                  () => userGroup.mutateAsync({ id: m.id, group: name, member: false }),
                  `Removed ${m.username} from group`
                );
            }}
          />
        </>
      )}
    </div>
  );
}
