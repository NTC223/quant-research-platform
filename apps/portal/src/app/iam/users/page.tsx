'use client';

import { useState } from 'react';
import { toast } from 'sonner';

import { ConfirmDialog } from '@/components/confirm-dialog';
import { EmptyState } from '@/components/empty-state';
import { ErrorAlert, errorText, PasswordDialog } from '@/components/iam/common';
import { CreateUserDialog, UserTable } from '@/components/iam/user-table';
import { PageHeader } from '@/components/page-header';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  useCreateUser,
  useDeleteUser,
  useMe,
  useResetPassword,
  useSetUserEnabled,
  useUsers,
  type UserSummary,
} from '@/lib/api';

export default function UsersPage() {
  const { data: me } = useMe();
  const { data: users, error, isLoading } = useUsers();
  const createUser = useCreateUser();
  const resetPassword = useResetPassword();
  const setEnabled = useSetUserEnabled();
  const deleteUser = useDeleteUser();

  const [creating, setCreating] = useState(false);
  const [pending, setPending] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ username: string; password: string } | null>(null);

  const [deleting, setDeleting] = useState<UserSummary | null>(null);

  const canManage = !!me?.can.manageUsers;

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
      <PageHeader
        title="Internal users"
        description="Accounts that log in to the portal and services through Keycloak."
        actions={canManage ? <Button onClick={() => setCreating(true)}>Create user</Button> : undefined}
      />
      <ErrorAlert message={error ? errorText(error) : actionError} />
      {isLoading && (
        <div className="space-y-2">
          {Array.from({ length: 5 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      )}
      {users && users.length === 0 && (
        <EmptyState
          title="No users yet"
          description="Create the first user to grant login access to the portal and services."
          action={canManage ? <Button onClick={() => setCreating(true)}>Create user</Button> : undefined}
        />
      )}
      {users && users.length > 0 && (
        <UserTable
          users={users}
          canManage={canManage}
          onToggleEnabled={(u: UserSummary) =>
            act(
              () => setEnabled.mutateAsync({ id: u.id, enabled: !u.enabled }),
              `${u.enabled ? 'Disabled' : 'Enabled'} ${u.username}`
            )
          }
          onResetPassword={(u) =>
            act(async () => {
              const r = await resetPassword(u.id);
              setSecret({ username: u.username, password: r.temporary_password });
            })
          }
          onDelete={(u) => setDeleting(u)}
        />
      )}
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(o) => {
          if (!o) setDeleting(null);
        }}
        title={`Delete user ${deleting?.username ?? ''}?`}
        description="The user immediately loses login access to every service. This cannot be undone. To block temporarily, disable the user instead."
        confirmLabel="Delete user"
        destructive
        onConfirm={() => {
          const u = deleting;
          if (u) void act(() => deleteUser.mutateAsync(u.id), `Deleted user ${u.username}`);
        }}
      />
      <CreateUserDialog
        open={creating}
        onOpenChange={(o) => {
          setCreating(o);
          if (!o) setFormError(null);
        }}
        error={formError}
        pending={pending}
        onCreate={async (u) => {
          setPending(true);
          setFormError(null);
          try {
            const r = await createUser(u);
            setCreating(false);
            toast.success(`Created user ${u.username}`);
            setSecret({ username: u.username, password: r.temporary_password });
          } catch (e) {
            setFormError(errorText(e));
          } finally {
            setPending(false);
          }
        }}
      />
      <PasswordDialog
        username={secret?.username ?? ''}
        password={secret?.password ?? null}
        onClose={() => setSecret(null)}
      />
    </div>
  );
}
