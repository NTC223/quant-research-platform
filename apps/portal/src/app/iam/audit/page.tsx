'use client';

import { useState } from 'react';

import { EmptyState } from '@/components/empty-state';
import { ErrorAlert, errorText } from '@/components/iam/common';
import { PageHeader } from '@/components/page-header';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useAudit } from '@/lib/api';

export default function AuditPage() {
  const [target, setTarget] = useState('');
  const { data, error, isLoading } = useAudit(100, target);

  return (
    <div className="space-y-4">
      <PageHeader title="Audit Log" description="The 100 most recent changes to users, groups and policies." />
      <div className="flex max-w-sm flex-col gap-1">
        <Label htmlFor="audit-target">Filter by target</Label>
        <Input id="audit-target" value={target} onChange={(e) => setTarget(e.target.value)} />
      </div>
      <ErrorAlert message={error ? errorText(error) : null} />
      {isLoading && (
        <div className="space-y-2">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      )}
      {data && data.length === 0 && <EmptyState title="No changes recorded yet" />}
      {data && data.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Time</TableHead>
              <TableHead>Actor</TableHead>
              <TableHead>Action</TableHead>
              <TableHead>Target</TableHead>
              <TableHead>Changes</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.map((e) => (
              <TableRow key={e.id}>
                <TableCell>{new Date(e.at).toLocaleString('en-GB')}</TableCell>
                <TableCell>{e.actor_username}</TableCell>
                <TableCell>{e.action}</TableCell>
                <TableCell>{e.target}</TableCell>
                <TableCell>
                  <details>
                    <summary className="cursor-pointer text-xs text-muted-foreground">Details</summary>
                    <pre className="max-w-md overflow-auto font-mono text-xs">
                      {JSON.stringify({ before: e.before, after: e.after }, null, 2)}
                    </pre>
                  </details>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
