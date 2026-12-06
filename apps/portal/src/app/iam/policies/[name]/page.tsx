'use client';

import { useParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import { toast } from 'sonner';

import { ErrorAlert, errorText } from '@/components/iam/common';
import { PolicyEditor, type PolicyDoc } from '@/components/iam/policy-editor';
import { PageHeader } from '@/components/page-header';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { NativeSelect } from '@/components/ui/native-select';
import {
  useAttachment,
  useCatalog,
  useGroups,
  useMe,
  usePolicy,
  useUpdatePolicy,
  useUsers,
} from '@/lib/api';

export default function PolicyDetailPage() {
  const params = useParams<{ name: string }>();
  const name = decodeURIComponent(params.name);
  const { data: me } = useMe();
  const { data: policy, error, isLoading } = usePolicy(name);
  const { data: catalog } = useCatalog();
  const { data: users } = useUsers();
  const { data: groups } = useGroups();
  const update = useUpdatePolicy();
  const attachment = useAttachment();

  const [description, setDescription] = useState('');
  const [doc, setDoc] = useState<PolicyDoc | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [jsonValid, setJsonValid] = useState(true);
  const [saved, setSaved] = useState(false);
  const [attError, setAttError] = useState<string | null>(null);
  const [ptype, setPtype] = useState<'user' | 'group'>('group');
  const [pid, setPid] = useState('');

  const loaded = policy?.name;
  useEffect(() => {
    if (policy) {
      setDescription(policy.description);
      setDoc(policy.document);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded]);

  const canEdit = !!me?.can.managePolicies && !!policy && !policy.locked;
  const canAttach = !!me?.can.managePolicies;

  async function save() {
    if (!doc || !jsonValid) return;
    setSaveError(null);
    setSaved(false);
    try {
      await update.mutateAsync({ name, description, document: doc });
      setSaved(true);
      toast.success('Policy saved');
    } catch (e) {
      setSaveError(errorText(e));
    }
  }

  async function attach(attachFlag: boolean, type: 'user' | 'group', id: string) {
    setAttError(null);
    try {
      await attachment.mutateAsync({ attach: attachFlag, policy: name, principal_type: type, principal_id: id });
      setPid('');
      toast.success(`${attachFlag ? 'Attached' : 'Detached'} ${name}`);
    } catch (e) {
      setAttError(errorText(e));
    }
  }

  const userName = (id: string) => users?.find((u) => u.id === id)?.username ?? id;
  const options =
    ptype === 'user'
      ? (users ?? []).map((u) => ({ value: u.id, label: u.username }))
      : (groups ?? []).map((g) => ({ value: g.name, label: g.name }));

  return (
    <div className="space-y-6">
      <PageHeader
        title={name}
        actions={policy?.locked ? <Badge variant="outline">Locked — read-only</Badge> : undefined}
      />
      <ErrorAlert message={error ? errorText(error) : null} />
      {isLoading && (
        <div className="space-y-3" aria-busy="true">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      )}
      {policy && doc && (
        <>
          <div className="flex max-w-xl flex-col gap-1">
            <Label htmlFor="policy-desc">Description</Label>
            <Input
              id="policy-desc"
              value={description}
              readOnly={!canEdit}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <PolicyEditor
            value={doc}
            onChange={setDoc}
            onValidityChange={setJsonValid}
            catalog={catalog?.actions ?? []}
            disabled={!canEdit}
          />
          <ErrorAlert message={saveError} />
          {saved && <p className="text-sm text-success">Saved.</p>}
          {canEdit && (
            <Button onClick={save} disabled={update.isPending || !jsonValid}>
              Save
            </Button>
          )}

          <section className="space-y-2">
            <h2 className="font-medium">Attached to</h2>
            {policy.attachments.length === 0 && (
              <p className="text-sm text-muted-foreground">Not attached to anyone.</p>
            )}
            <ul className="space-y-1 text-sm">
              {policy.attachments.map((a) => (
                <li key={`${a.principal_type}:${a.principal_id}`} className="flex items-center gap-2">
                  <span>
                    {a.principal_type}: {a.principal_type === 'user' ? userName(a.principal_id) : a.principal_id}
                  </span>
                  {canAttach && (
                    <Button
                      size="sm"
                      variant="outline"
                      aria-label={`Detach ${a.principal_type} ${a.principal_id}`}
                      onClick={() => attach(false, a.principal_type, a.principal_id)}
                    >
                      Detach
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {canAttach && (
              <div className="flex flex-wrap items-center gap-2">
                <NativeSelect
                  aria-label="Principal type"
                  value={ptype}
                  onChange={(e) => {
                    setPtype(e.target.value as 'user' | 'group');
                    setPid('');
                  }}
                >
                  <option value="group">group</option>
                  <option value="user">user</option>
                </NativeSelect>
                <NativeSelect aria-label="Principal" value={pid} onChange={(e) => setPid(e.target.value)}>
                  <option value="">-- Select --</option>
                  {options.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </NativeSelect>
                <Button size="sm" disabled={!pid} onClick={() => attach(true, ptype, pid)}>
                  Attach
                </Button>
              </div>
            )}
            <ErrorAlert message={attError} />
          </section>
        </>
      )}
    </div>
  );
}
