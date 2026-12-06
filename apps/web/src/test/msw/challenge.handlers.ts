import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type ChallengeMeResponse = components['schemas']['ChallengeMeResponse'];
type ChallengeLeaderboardResponse = components['schemas']['ChallengeLeaderboardResponse'];

export const challengeMeFixture: ChallengeMeResponse = {
  total: 12500,
  level: 'gold',
  rank: 1,
  alpha_count: 6,
  next_level: null,
  next_level_threshold: null,
  daily: [
    { et_date: '2026-10-16', points: 1657 },
    { et_date: '2026-10-15', points: 2000 },
  ],
  ledger: [
    {
      alpha_id: 101,
      alpha_name: 'alpha-1',
      et_date: '2026-10-16',
      points_awarded: 1657,
      points_raw: 1657.0,
      formula_version: 'p3-v1',
      created_at: '2026-10-16T14:00:00Z',
    },
    {
      alpha_id: null,
      alpha_name: null,
      et_date: '2026-10-17',
      points_awarded: 2000,
      points_raw: 2000.0,
      formula_version: 'p3-v2',
      created_at: '2026-10-17T03:00:00Z',
    },
  ],
};

export const challengeMeEmptyFixture: ChallengeMeResponse = {
  total: 0,
  level: 'none',
  rank: null,
  alpha_count: 0,
  next_level: 'bronze',
  next_level_threshold: 1000,
  daily: [],
  ledger: [],
};

export const challengeLeaderboardFixture: ChallengeLeaderboardResponse = {
  items: [
    {
      rank: 1,
      user_id: 1,
      username: 'alice',
      total: 15000,
      level: 'gold',
      alpha_count: 3,
    },
    {
      rank: 1,
      user_id: 2,
      username: 'bob',
      total: 15000,
      level: 'gold',
      alpha_count: 3,
    },
    {
      rank: 3,
      user_id: 3,
      username: 'charlie',
      total: 8000,
      level: 'silver',
      alpha_count: 3,
    },
  ],
  total: 3,
};

export const challengeHandlers = [
  http.get('*/api/v1/challenge/me', () => HttpResponse.json(challengeMeFixture)),
  http.get('*/api/v1/challenge/leaderboard', () => HttpResponse.json(challengeLeaderboardFixture)),
];
