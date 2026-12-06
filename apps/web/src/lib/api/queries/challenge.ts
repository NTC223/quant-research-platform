import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import { queryKeys, type QueryParams } from '@/lib/query-keys';

export interface ChallengeLeaderboardParams {
  limit?: number;
  offset?: number;
}

export interface ChallengeMeParams {
  ledger_limit?: number;
  ledger_offset?: number;
}

function compact<T extends object>(params: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== ''),
  ) as Partial<T>;
}

export function useChallengeMe(params?: ChallengeMeParams) {
  const query = compact(params ?? {});
  const queryKeyParam: QueryParams | undefined =
    Object.keys(query).length > 0 ? (query as QueryParams) : undefined;
  return useQuery({
    queryKey: queryKeys.challenge.me(queryKeyParam),
    queryFn: () =>
      api.GET('/api/v1/challenge/me', { params: { query } }).then(unwrap),
  });
}

export function useChallengeLeaderboard(
  limitOrParams?: number | ChallengeLeaderboardParams,
  maybeOffset?: number,
) {
  let limit = 50;
  let offset = 0;
  if (typeof limitOrParams === 'number') {
    limit = limitOrParams;
    offset = maybeOffset ?? 0;
  } else if (limitOrParams && typeof limitOrParams === 'object') {
    limit = limitOrParams.limit ?? 50;
    offset = limitOrParams.offset ?? 0;
  }
  const query = compact({ limit, offset });
  return useQuery({
    queryKey: queryKeys.challenge.leaderboard({ limit, offset }),
    queryFn: () =>
      api.GET('/api/v1/challenge/leaderboard', { params: { query } }).then(unwrap),
  });
}
