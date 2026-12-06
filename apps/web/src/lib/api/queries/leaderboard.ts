import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import { queryKeys } from '@/lib/query-keys';

export interface LeaderboardParams {
  date?: string;
  limit: number;
  offset: number;
  user_id?: number;
  rank_status?: string;
}

function compact<T extends object>(params: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== ''),
  ) as Partial<T>;
}

export function useLeaderboard(params: LeaderboardParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.leaderboard.list(query),
    queryFn: () =>
      api.GET('/api/v1/leaderboard', { params: { query } }).then(unwrap),
  });
}

export function useRankHistory(alphaId: number | null, params?: { limit?: number }) {
  const query = compact({ limit: params?.limit ?? 365 });
  return useQuery({
    queryKey: queryKeys.leaderboard.rankHistory(alphaId ?? -1, query),
    queryFn: () =>
      api
        .GET('/api/v1/alphas/{alpha_id}/rank-history', {
          params: { path: { alpha_id: alphaId as number }, query },
        })
        .then(unwrap),
    enabled: alphaId !== null,
  });
}
