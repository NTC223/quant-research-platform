'use client';

import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import type { components } from '@/lib/api/schema';
import { ErrorState } from '@/components/data/error-state';
import { EmptyState } from '@/components/data/empty-state';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { formatDate } from '@/components/data/format';
import { useRankHistory } from '@/lib/api/queries/leaderboard';

type LeaderboardItem = components['schemas']['LeaderboardItem'];

export function RankHistoryDialog({
  item,
  onClose,
}: {
  item: LeaderboardItem | null;
  onClose: () => void;
}) {
  const query = useRankHistory(item?.alpha_id ?? null);

  const points = (query.data?.items ?? [])
    .filter((p) => p.rank_position !== null)
    .map((p) => ({ ngay: formatDate(p.datetime), hang: p.rank_position as number }));

  return (
    <Dialog open={item !== null} onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Lịch sử hạng — {item?.alpha_name ?? ''}</DialogTitle>
          <DialogDescription>
            Hạng theo ngày. Trục dọc đảo chiều: hạng 1 nằm trên cùng.
          </DialogDescription>
        </DialogHeader>

        {query.isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : query.error ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : points.length === 0 ? (
          <EmptyState
            title="Chưa có lịch sử hạng"
            description="Alpha này chưa từng được xếp hạng, hoặc mọi bản ghi đều chưa có thứ hạng."
          />
        ) : (
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={points} margin={{ top: 8, right: 8, bottom: 8, left: 8 }}>
                <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                <XAxis dataKey="ngay" tick={{ fontSize: 11 }} />
                <YAxis reversed allowDecimals={false} tick={{ fontSize: 11 }} />
                <Tooltip formatter={(v) => [`#${v}`, 'Hạng']} />
                <Line type="monotone" dataKey="hang" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
