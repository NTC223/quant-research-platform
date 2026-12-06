'use client';

import { useState } from 'react';

import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useUpdateAlpha } from '@/lib/api/queries/alphas';
import type { components } from '@/lib/api/schema';

type Alpha = components['schemas']['AlphaResponse'];

export function AlphaEditForm({
  alpha,
  onDone,
}: {
  alpha: Alpha;
  onDone: (data?: Alpha) => void;
}) {
  const [name, setName] = useState(alpha.name);
  const [description, setDescription] = useState(alpha.description ?? '');
  const update = useUpdateAlpha();

  return (
    <form
      className="grid max-w-xl gap-4 py-4"
      onSubmit={(e) => {
        e.preventDefault();
        update.mutate(
          { id: alpha.id, patch: { name } },
          {
            onSuccess: (data) => {
              onDone(data);
            },
          },
        );
      }}
    >
      <div className="grid gap-1.5">
        <Label htmlFor="edit-name">Tên</Label>
        <Input id="edit-name" value={name} onChange={(e) => setName(e.target.value)} />
      </div>

      <div className="grid gap-1.5">
        <Label htmlFor="edit-desc">Mô tả</Label>
        <Input
          id="edit-desc"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
      </div>

      {update.error ? <ErrorState error={update.error} /> : null}

      <div className="flex gap-2">
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? 'Đang lưu…' : 'Lưu'}
        </Button>
        <Button type="button" variant="ghost" onClick={() => onDone()}>
          Huỷ
        </Button>
      </div>
    </form>
  );
}
