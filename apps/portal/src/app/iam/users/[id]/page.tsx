'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { toast } from 'sonner';

import { ConfirmDialog } from '@/components/confirm-dialog';
import { ErrorAlert, errorText } from '@/components/iam/common';
import { PageHeader } from '@/components/page-header';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { NativeSelect } from '@/components/ui/native-select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useGroups, useMe, useUser, useUserEffective, useUserGroup } from '@/lib/api';

export default function UserDetailPage() {
  const params = useParams<{ id: string }>();
  const id = decodeURIComponent(params.id);
  const { data: me } = useMe();
  const { data: user, error, isLoading } = useUser(id);
  const { data: effective } = useUserEffective(id);
  const { data: groups } = useGroups();
  const userGroup = useUserGroup();
  const [pick, setPick] = useState('');
  const [actionError, setActionError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const canManage = !!me?.can.manageUsers;

  async function setMember(group: string, member: boolean) {
    setActionError(null);
    try {
      await userGroup.mutateAsync({ id, group, member });
      setPick('');
      const who = user?.username ?? id;
      toast.success(member ? `Added ${who} to group` : `Removed ${who} from group`);
    } catch (e) {
      setActionError(errorText(e));
    }
  }

  const addable = (groups ?? []).filter((g) => !user?.groups.includes(g.name));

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
      {user && (
        <>
          <PageHeader
            title={user.username}
            description={user.email}
            actions={
              <Badge variant={user.enabled ? 'success' : 'warning'}>
                {user.enabled ? 'Enabled' : 'Disabled'}
              </Badge>
            }
          />

          <section className="space-y-2">
            <h2 className="font-medium">Groups</h2>
            <div className="flex flex-wrap gap-2">
              {user.groups.length === 0 && <span className="text-sm text-muted-foreground">Not in any group</span>}
              {user.groups.map((g) => (
                <Badge key={g} variant="outline" className="gap-2">
                  {g}
                  {canManage && (
                    <button aria-label={`Remove from ${g}`} onClick={() => setRemoving(g)}>
                      ×
                    </button>
                  )}
                </Badge>
              ))}
            </div>
            {canManage && (
              <div className="flex items-center gap-2">
                <NativeSelect
                  aria-label="Add to group"
                  value={pick}
                  onChange={(e) => setPick(e.target.value)}
                >
                  <option value="">-- Select group --</option>
                  {addable.map((g) => (
                    <option key={g.name} value={g.name}>
                      {g.name}
                    </option>
                  ))}
                </NativeSelect>
                <Button size="sm" disabled={!pick} onClick={() => setMember(pick, true)}>
                  Add
                </Button>
              </div>
            )}
            <ErrorAlert message={actionError} />
          </section>

          <ConfirmDialog
            open={removing !== null}
            onOpenChange={(o) => {
              if (!o) setRemoving(null);
            }}
            title={`Remove ${user.username} from ${removing ?? ''}?`}
            description={`${user.username} loses the permissions granted by policies attached to this group.`}
            confirmLabel="Remove from group"
            destructive
            onConfirm={() => {
              const g = removing;
              setRemoving(null);
              if (g) void setMember(g, false);
            }}
          />

          <section className="space-y-2">
            <h2 className="font-medium">Directly attached policies</h2>
            <div className="flex flex-wrap gap-2">
              {user.policies.length === 0 && <span className="text-sm text-muted-foreground">None.</span>}
              {user.policies.map((p) => (
                <Link key={p} href={`/iam/policies/${encodeURIComponent(p)}`}>
                  <Badge variant="outline">{p}</Badge>
                </Link>
              ))}
            </div>
          </section>
        </>
      )}
      {effective && (
        <section className="space-y-2">
          <h2 className="font-medium">Effective permissions</h2>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Action</TableHead>
                <TableHead>Result</TableHead>
                <TableHead>Policy</TableHead>
                <TableHead>Statement</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {effective.map((e) => (
                <TableRow key={e.action}>
                  <TableCell>{e.action}</TableCell>
                  <TableCell>
                    <Badge variant={e.allowed ? 'success' : 'destructive'}>{e.allowed ? 'Allow' : 'Deny'}</Badge>
                  </TableCell>
                  <TableCell>{e.policy ?? '—'}</TableCell>
                  <TableCell>{e.statement ?? '—'}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}
    </div>
  );
}
