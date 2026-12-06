import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type LeaderboardResponse = components['schemas']['LeaderboardResponse'];
type RankHistoryResponse = components['schemas']['RankHistoryResponse'];

export const leaderboardFixture: LeaderboardResponse = {
  items: [
    {
      alpha_id: 1,
      alpha_name: 'alpha của tôi',
      author: 'cong',
      datetime: '2026-09-01T00:00:00Z',
      rank_position: 1,
      rank_score: 3.21,
      rank_status: 'ranked',
      metrics_snapshot: { sharpe: 2.1, returns: 0.31 },
    },
    {
      alpha_id: 2,
      alpha_name: 'alpha người khác',
      author: 'someone',
      datetime: '2026-09-01T00:00:00Z',
      rank_position: 2,
      rank_score: 1.05,
      rank_status: 'ranked',
      metrics_snapshot: null,
    },
  ],
  total: 57,
};

export const rankHistoryFixture: RankHistoryResponse = {
  items: [
    { datetime: '2026-08-30T00:00:00Z', rank_position: 5, rank_score: 1.0, rank_status: 'ranked' },
    { datetime: '2026-08-31T00:00:00Z', rank_position: 3, rank_score: 2.0, rank_status: 'ranked' },
    { datetime: '2026-09-01T00:00:00Z', rank_position: 1, rank_score: 3.21, rank_status: 'ranked' },
  ],
  total: 3,
};

export const leaderboardHandlers = [
  http.get('*/api/v1/leaderboard', () => HttpResponse.json(leaderboardFixture)),
  http.get('*/api/v1/alphas/:id/rank-history', () => HttpResponse.json(rankHistoryFixture)),
];
