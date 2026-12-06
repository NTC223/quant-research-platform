'use client';

import { useState } from 'react';

import { ErrorAlert, errorText } from '@/components/iam/common';
import { PageHeader } from '@/components/page-header';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { NativeSelect } from '@/components/ui/native-select';
import { useCatalog, useSimulate, useUsers } from '@/lib/api';

export default function SimulatorPage() {
  const { data: users } = useUsers();
  const { data: catalog } = useCatalog();
  const simulate = useSimulate();
  const [userId, setUserId] = useState('');
  const [action, setAction] = useState('');

  const r = simulate.data;
  return (
    <div className="space-y-4">
      <PageHeader
        title="Access simulator"
        description="Check whether a user may perform an action, and which policy decides."
      />
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <Label htmlFor="sim-user">User</Label>
          <NativeSelect id="sim-user" value={userId} onChange={(e) => setUserId(e.target.value)}>
            <option value="">-- Select user --</option>
            {users?.map((u) => (
              <option key={u.id} value={u.id}>
                {u.username}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="sim-action">Action</Label>
          <NativeSelect id="sim-action" value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">-- Select action --</option>
            {catalog?.actions.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </NativeSelect>
        </div>
        <Button
          disabled={!userId || !action || simulate.isPending}
          onClick={() => simulate.mutate({ user_id: userId, action })}
        >
          Simulate
        </Button>
      </div>
      <ErrorAlert message={simulate.error ? errorText(simulate.error) : null} />
      {r && (
        <div
          data-testid="sim-result"
          className={`space-y-1 rounded-md border border-l-4 p-4 text-sm ${
            r.allowed ? 'border-success' : 'border-destructive'
          }`}
        >
          <p className="text-2xl font-semibold">{r.allowed ? 'Allowed' : 'Denied'}</p>
          <Badge variant={r.allowed ? 'success' : 'destructive'}>{r.allowed ? 'Allow' : 'Deny'}</Badge>
          {r.policy ? (
            <>
              <p>Policy: {r.policy}</p>
              <p>Statement: {r.statement ?? '—'}</p>
            </>
          ) : (
            <p className="text-muted-foreground">No matching policy — denied by default.</p>
          )}
        </div>
      )}
    </div>
  );
}
