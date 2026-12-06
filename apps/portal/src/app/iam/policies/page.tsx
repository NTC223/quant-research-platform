'use client';

import Link from 'next/link';
import { useState } from 'react';
import { toast } from 'sonner';

import { ConfirmDialog } from '@/components/confirm-dialog';
import { EmptyState } from '@/components/empty-state';
import { ErrorAlert, errorText } from '@/components/iam/common';
import { PolicyEditor, POLICY_VERSION, type PolicyDoc } from '@/components/iam/policy-editor';
import { PageHeader } from '@/components/page-header';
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
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useCatalog, useCreatePolicy, useDeletePolicy, useMe, usePolicies } from '@/lib/api';

const blank = (): PolicyDoc => ({
  Version: POLICY_VERSION,
  Statement: [{ Effect: 'Allow', Action: [], Resource: '*' }],
});

export default function PoliciesPage() {
  const { data: me } = useMe();
  const { data: policies, error, isLoading } = usePolicies();
  const { data: catalog } = useCatalog();
  const createPolicy = useCreatePolicy();
  const deletePolicy = useDeletePolicy();

  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [doc, setDoc] = useState<PolicyDoc>(blank);
  const [formError, setFormError] = useState<string | null>(null);
  const [jsonValid, setJsonValid] = useState(true);
  const [actionError, setActionError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const canManage = !!me?.can.managePolicies;

  async function submit() {
    setFormError(null);
    try {
      await createPolicy.mutateAsync({ name, description, document: doc });
      toast.success(`Created policy ${name}`);
      setCreating(false);
      setName('');
      setDescription('');
      setDoc(blank());
    } catch (e) {
      setFormError(errorText(e));
    }
  }

  async function remove(n: string) {
    setActionError(null);
    try {
      await deletePolicy.mutateAsync(n);
      toast.success(`Deleted policy ${n}`);
    } catch (e) {
      setActionError(errorText(e));
    }
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Policies"
        description="Permission sets attached to users or groups."
        actions={canManage ? <Button onClick={() => setCreating(true)}>Create policy</Button> : undefined}
      />
      <ErrorAlert message={error ? errorText(error) : actionError} />
      {isLoading && (
        <div className="space-y-2">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      )}
      {policies && policies.length === 0 && <EmptyState title="No policies yet" />}
      {policies && policies.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Description</TableHead>
              <TableHead>Status</TableHead>
              {canManage && <TableHead>Actions</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {policies.map((p) => (
              <TableRow key={p.name}>
                <TableCell>
                  <Link href={`/iam/policies/${encodeURIComponent(p.name)}`} className="text-primary hover:underline">
                    {p.name}
                  </Link>
                </TableCell>
                <TableCell>{p.description}</TableCell>
                <TableCell>{p.locked && <Badge variant="outline">Locked</Badge>}</TableCell>
                {canManage && (
                  <TableCell>
                    {!p.locked && (
                      <div className="flex gap-2">
                        <Link
                          href={`/iam/policies/${encodeURIComponent(p.name)}`}
                          aria-label={`Edit ${p.name}`}
                          className="inline-flex h-8 items-center rounded-md border border-input px-3 text-xs"
                        >
                          Edit
                        </Link>
                        <Button
                          size="sm"
                          variant="destructive"
                          aria-label={`Delete ${p.name}`}
                          onClick={() => setDeleting(p.name)}
                        >
                          Delete
                        </Button>
                      </div>
                    )}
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
        title={`Delete policy ${deleting ?? ''}?`}
        description="This cannot be undone. The server refuses to delete a policy that is still attached."
        confirmLabel="Delete policy"
        destructive
        onConfirm={() => {
          const n = deleting;
          if (n) void remove(n);
        }}
      />
      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="max-h-[90vh] max-w-3xl overflow-auto">
          <DialogHeader>
            <DialogTitle>Create policy</DialogTitle>
            <DialogDescription>Select actions in the Form tab or edit the JSON directly.</DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="flex flex-col gap-1">
              <Label htmlFor="new-policy-name">Policy name</Label>
              <Input id="new-policy-name" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="new-policy-desc">Description</Label>
              <Input id="new-policy-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
            </div>
            <PolicyEditor
              value={doc}
              onChange={setDoc}
              onValidityChange={setJsonValid}
              catalog={catalog?.actions ?? []}
            />
            <ErrorAlert message={formError} />
            <Button disabled={!name || !jsonValid || createPolicy.isPending} onClick={submit}>
              Create
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
