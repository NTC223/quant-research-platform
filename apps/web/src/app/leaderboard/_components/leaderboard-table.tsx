'use client';

import type { components } from '@/lib/api/schema';
import { DataTable, type Column } from '@/components/data/data-table';
import { formatDate, formatMetric } from '@/components/data/format';
import { StatusBadge } from '@/components/data/status-badge';
import { Button } from '@/components/ui/button';

type LeaderboardItem = components['schemas']['LeaderboardItem'];

function metric(snapshot: LeaderboardItem['metrics_snapshot'], key: string): number | null {
  if (!snapshot || typeof snapshot !== 'object') return null;
  const v = (snapshot as Record<string, unknown>)[key];
  return typeof v === 'number' ? v : null;
}

export function LeaderboardTable({
  items,
  isLoading,
  error,
  onRetry,
  currentUserName,
  onOpenHistory,
}: {
  items: LeaderboardItem[] | undefined;
  isLoading: boolean;
  error: unknown;
  onRetry: () => void;
  currentUserName: string | null;
  onOpenHistory: (item: LeaderboardItem) => void;
}) {
  const columns: Column<LeaderboardItem>[] = [
    {
      key: 'rank',
      header: 'Hạng',
      cell: (r) => (r.rank_position === null ? '—' : `#${r.rank_position}`),
      className: 'w-20',
    },
    {
      key: 'name',
      header: 'Alpha',
      cell: (r) => (
        <div className="flex items-center gap-2">
          <span>{r.alpha_name}</span>
          {currentUserName !== null && r.author === currentUserName ? (
            <span className="rounded bg-primary/15 px-1.5 py-0.5 text-xs text-primary">
              của bạn
            </span>
          ) : null}
        </div>
      ),
    },
    { key: 'author', header: 'Tác giả', cell: (r) => r.author ?? '—' },
    { key: 'status', header: 'Trạng thái', cell: (r) => <StatusBadge status={r.rank_status} /> },
    { key: 'score', header: 'Điểm', cell: (r) => formatMetric(r.rank_score) },
    { key: 'sharpe', header: 'Sharpe', cell: (r) => formatMetric(metric(r.metrics_snapshot, 'sharpe')) },
    { key: 'date', header: 'Ngày', cell: (r) => formatDate(r.datetime) },
    {
      key: 'history',
      header: '',
      cell: (r) => (
        <Button variant="ghost" size="sm" onClick={() => onOpenHistory(r)}>
          Lịch sử hạng
        </Button>
      ),
    },
  ];

  return (
    <DataTable
      columns={columns}
      rows={items}
      rowKey={(r) => r.alpha_id}
      isLoading={isLoading}
      error={error}
      onRetry={onRetry}
      emptyTitle="Chưa có bảng xếp hạng"
      emptyDescription="Chưa có ngày xếp hạng nào được tính, hoặc bộ lọc không khớp alpha nào."
    />
  );
}
