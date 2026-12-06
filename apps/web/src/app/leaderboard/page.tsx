'use client';

import { useState } from 'react';

import type { components } from '@/lib/api/schema';
import { Pagination } from '@/components/data/pagination';
import { useLeaderboard } from '@/lib/api/queries/leaderboard';
import { useCurrentUser } from '@/lib/use-current-user';

import { LeaderboardFilters, type LeaderboardFilterValues } from './_components/leaderboard-filters';
import { LeaderboardTable } from './_components/leaderboard-table';
import { RankHistoryDialog } from './_components/rank-history-dialog';

type LeaderboardItem = components['schemas']['LeaderboardItem'];

const PAGE_SIZE = 50;

export default function LeaderboardPage() {
  const { user } = useCurrentUser();
  const [offset, setOffset] = useState(0);
  const [filters, setFilters] = useState<LeaderboardFilterValues>({
    date: '',
    rank_status: '',
    chi_alpha_cua_toi: false,
  });
  const [historyFor, setHistoryFor] = useState<LeaderboardItem | null>(null);

  const query = useLeaderboard({
    limit: PAGE_SIZE,
    offset,
    date: filters.date || undefined,
    rank_status: filters.rank_status || undefined,
    user_id: filters.chi_alpha_cua_toi ? user?.id : undefined,
  });

  const total = query.data?.total ?? 0;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="container py-8">
      <h1 className="text-2xl font-semibold">Bảng xếp hạng</h1>

      <LeaderboardFilters
        value={filters}
        onChange={(next) => {
          setFilters(next);
          setOffset(0);
        }}
        disabledMine={!user}
      />

      <LeaderboardTable
        items={query.data?.items}
        isLoading={query.isLoading}
        error={query.error}
        onRetry={() => query.refetch()}
        currentUserName={user?.username ?? null}
        onOpenHistory={setHistoryFor}
      />

      <Pagination
        page={page}
        pages={pages}
        total={total}
        onPageChange={(next) => setOffset((next - 1) * PAGE_SIZE)}
      />

      <RankHistoryDialog item={historyFor} onClose={() => setHistoryFor(null)} />
    </div>
  );
}
