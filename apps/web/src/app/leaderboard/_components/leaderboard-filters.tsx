'use client';

import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

export interface LeaderboardFilterValues {
  date: string;
  rank_status: string;
  chi_alpha_cua_toi: boolean;
}

export function LeaderboardFilters({
  value,
  onChange,
  disabledMine = false,
}: {
  value: LeaderboardFilterValues;
  onChange: (next: LeaderboardFilterValues) => void;
  disabledMine?: boolean;
}) {
  const set = (patch: Partial<LeaderboardFilterValues>) =>
    onChange({ ...value, ...patch });

  return (
    <div className="flex flex-wrap items-end gap-4 py-4">
      <div className="grid gap-1.5">
        <Label htmlFor="lb-date">Ngày xếp hạng</Label>
        <Input
          id="lb-date"
          type="date"
          value={value.date}
          onChange={(e) => set({ date: e.target.value })}
          className="w-44"
        />
      </div>

      <div className="grid gap-1.5">
        <Label htmlFor="lb-status">Trạng thái hạng</Label>
        <select
          id="lb-status"
          value={value.rank_status}
          onChange={(e) => set({ rank_status: e.target.value })}
          className="h-9 w-40 rounded-md border border-input bg-background px-3 text-sm"
        >
          <option value="">Tất cả</option>
          <option value="new">new</option>
          <option value="ranked">ranked</option>
          <option value="stale">stale</option>
        </select>
      </div>

      <div className="flex h-9 items-center gap-2">
        <input
          id="lb-mine"
          type="checkbox"
          checked={value.chi_alpha_cua_toi}
          disabled={disabledMine}
          onChange={(e) => set({ chi_alpha_cua_toi: e.target.checked })}
          className="h-4 w-4 rounded border-input"
        />
        <Label htmlFor="lb-mine">Chỉ alpha của tôi</Label>
      </div>
    </div>
  );
}
