'use client';

import { useState } from 'react';

import type { components } from '@/lib/api/schema';
import { formatDate } from '@/components/data/format';
import { useChallengeLeaderboard, useChallengeMe } from '@/lib/api/queries/challenge';
import { useCurrentUser } from '@/lib/use-current-user';

type ChallengeLeaderboardItem = components['schemas']['ChallengeLeaderboardItem'];

const PAGE_SIZE = 50;

const LEVEL_DOT: Record<string, string> = {
  gold: '#f5c518',
  silver: '#b8c0c8',
  bronze: '#c8814a',
};

function formatLevel(level: string | undefined): string {
  if (!level || level.toLowerCase() === 'none') return 'None';
  return level.charAt(0).toUpperCase() + level.slice(1).toLowerCase();
}

function LevelDot({ level }: { level: string | undefined }) {
  const color = LEVEL_DOT[level?.toLowerCase() ?? ''];
  if (!color) return <span className="text-[#68737d]">—</span>;
  return (
    <span
      role="img"
      aria-label={formatLevel(level)}
      title={formatLevel(level)}
      className="inline-block h-[18px] w-[18px] rounded-full"
      style={{ backgroundColor: color }}
    />
  );
}

function Avatar({ name }: { name: string }) {
  return (
    <span
      aria-hidden="true"
      className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#5b6b8c] text-xs font-bold uppercase text-white"
    >
      {name.charAt(0)}
    </span>
  );
}

const HEAD = 'px-4 py-3 text-left text-[13px] font-semibold text-white';

export default function ChallengePage() {
  const { user } = useCurrentUser();
  const [offset, setOffset] = useState(0);

  const meQuery = useChallengeMe();
  const leaderboardQuery = useChallengeLeaderboard(PAGE_SIZE, offset);

  const items: ChallengeLeaderboardItem[] = leaderboardQuery.data?.items ?? [];
  const total = leaderboardQuery.data?.total ?? 0;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const meLoaded = !meQuery.isLoading && !meQuery.isError;
  const myLevel = meLoaded ? meQuery.data?.level : undefined;
  const myScore = meLoaded ? (meQuery.data?.total ?? 0) : null;
  const myRank = meLoaded ? meQuery.data?.rank : undefined;
  const myAlphas = meLoaded ? (meQuery.data?.alpha_count ?? 0) : 0;
  const nextThreshold = meLoaded ? (meQuery.data?.next_level_threshold ?? null) : null;
  const progressPct =
    nextThreshold && myScore !== null
      ? Math.min(100, Math.max(0, Math.round((myScore / nextThreshold) * 100)))
      : 0;
  const daily = meQuery.data?.daily ?? [];

  return (
    <div className="min-h-[calc(100vh-56px)] bg-[#343e51] px-6 py-8 text-[13px] text-[#333333]">
      <div className="mx-auto max-w-[1100px] space-y-4">
        <div className="mx-auto max-w-[860px] rounded bg-white">
          <div className="flex flex-wrap items-center justify-between gap-6 px-8 py-8">
            <h1 className="text-[22px] font-normal text-[#333333]" style={{ fontFamily: 'inherit' }}>Challenge</h1>
            <div
              className="rounded bg-[#e9ebed] px-5 py-4 text-base font-semibold"
              style={{ borderLeft: '3px solid #2aa6c9' }}
            >
              Leaderboard
            </div>
            <div className="flex items-center gap-8">
              <div className="text-center">
                <div className="text-sm text-[#68737d]">Level</div>
                <div className="mt-1 flex items-center justify-center gap-2 text-base font-semibold">
                  {meLoaded ? (
                    <>
                      <LevelDot level={myLevel} />
                      <span>{formatLevel(myLevel)}</span>
                    </>
                  ) : (
                    <span>—</span>
                  )}
                </div>
              </div>
              <div className="text-center">
                <div className="text-sm text-[#68737d]">Score</div>
                <div className="mt-1 text-base font-semibold">
                  {myScore === null ? '—' : myScore.toLocaleString()}
                </div>
              </div>
              {nextThreshold !== null ? (
                <>
                  <div className="w-[150px] text-center" aria-label="Progress to next level">
                    <div className="text-sm text-[#2aa6c9]">{progressPct}%</div>
                    <div className="mt-1 h-[3px] w-full rounded bg-[#d8dcde]">
                      <div
                        className="h-full rounded bg-[#2aa6c9]"
                        style={{ width: `${progressPct}%` }}
                      />
                    </div>
                  </div>
                  <div className="text-center">
                    <div className="text-sm text-[#68737d]">Next Level</div>
                    <div className="mt-1 text-base font-semibold">
                      {nextThreshold.toLocaleString()}
                    </div>
                  </div>
                </>
              ) : null}
            </div>
          </div>
        </div>

        <div className="overflow-hidden rounded">
          <table className="w-full table-fixed border-collapse">
            <thead className="bg-black">
              <tr>
                <th className={`${HEAD} w-[140px] text-center`}>Rank</th>
                <th className={HEAD}>User</th>
                <th className={`${HEAD} w-[140px]`}>Level</th>
                <th className={`${HEAD} w-[180px] text-center`}>Score</th>
                <th className={`${HEAD} w-[140px] text-center`}>Alphas</th>
              </tr>
            </thead>
            <tbody>
              {user !== null && meLoaded ? (
                <tr className="bg-white">
                  <td className="px-4 py-4 text-center font-semibold">{myRank ?? '—'}</td>
                  <td className="px-4 py-4">
                    <div className="flex items-center gap-3">
                      <Avatar name={user.username} />
                      <span className="font-semibold text-[#1f73b7]">{user.username} (Me)</span>
                    </div>
                  </td>
                  <td className="px-4 py-4">
                    <LevelDot level={myLevel} />
                  </td>
                  <td className="px-4 py-4 text-center">{(myScore ?? 0).toLocaleString()}</td>
                  <td className="px-4 py-4 text-center">{myAlphas.toLocaleString()}</td>
                </tr>
              ) : null}
            </tbody>
          </table>

          <div className="mt-3 overflow-hidden rounded bg-white">
            {leaderboardQuery.isLoading ? (
              <p className="px-4 py-8 text-center text-xs text-[#68737d]">Loading…</p>
            ) : leaderboardQuery.isError ? (
              <div role="alert" className="px-4 py-8 text-center text-xs text-[#68737d]">
                Could not load the leaderboard.{' '}
                <button
                  type="button"
                  onClick={() => leaderboardQuery.refetch()}
                  className="font-medium text-[#1f73b7] underline"
                >
                  Retry
                </button>
              </div>
            ) : items.length === 0 ? (
              <p className="px-4 py-8 text-center text-xs text-[#68737d]">
                No one has Challenge points yet.
              </p>
            ) : (
              <table className="w-full table-fixed border-collapse">
                <tbody>
                  {items.map((r, i) => (
                    <tr
                      key={`${r.rank}-${r.user_id}`}
                      className={i % 2 === 1 ? 'bg-[#eceef2]' : 'bg-white'}
                    >
                      <td className="w-[140px] px-4 py-3.5 text-center font-semibold">{r.rank}</td>
                      <td className="px-4 py-3.5">
                        <div className="flex items-center gap-3">
                          <Avatar name={r.username} />
                          <span className="font-semibold text-[#1f73b7]">{r.username}</span>
                          {user !== null && r.user_id === user.id ? (
                            <span className="text-xs text-[#68737d]">(Me)</span>
                          ) : null}
                        </div>
                      </td>
                      <td className="w-[140px] px-4 py-3.5">
                        <LevelDot level={r.level} />
                      </td>
                      <td className="w-[180px] px-4 py-3.5 text-center">
                        {r.total.toLocaleString()}
                      </td>
                      <td className="w-[140px] px-4 py-3.5 text-center">
                        {r.alpha_count.toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {pages > 1 ? (
              <div className="flex items-center justify-between border-t border-[#e9ebed] px-4 py-3 text-xs text-[#68737d]">
                <span>
                  Page {page} of {pages} · {total} users
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={page <= 1}
                    onClick={() => setOffset((page - 2) * PAGE_SIZE)}
                    className="rounded border border-[#d8dcde] px-3 py-1 disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={page >= pages}
                    onClick={() => setOffset(page * PAGE_SIZE)}
                    className="rounded border border-[#d8dcde] px-3 py-1 disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              </div>
            ) : null}
          </div>
        </div>

        <div className="rounded bg-white">
          <h2 className="border-b border-[#e9ebed] px-4 py-3 text-sm font-semibold">
            My daily points (ET)
          </h2>
          {meQuery.isError ? (
            <div role="alert" className="px-4 py-6 text-xs text-[#68737d]">
              Could not load your points.{' '}
              <button
                type="button"
                onClick={() => meQuery.refetch()}
                className="font-medium text-[#1f73b7] underline"
              >
                Retry
              </button>
            </div>
          ) : daily.length === 0 ? (
            <p className="px-4 py-6 text-xs text-[#68737d]">
              {meQuery.isLoading
                ? 'Loading…'
                : 'No Challenge points yet. Submit an alpha to get started.'}
            </p>
          ) : (
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="text-left text-xs text-[#68737d]">
                  <th className="px-4 py-2 font-semibold">Date (ET)</th>
                  <th className="px-4 py-2 text-right font-semibold">Points</th>
                </tr>
              </thead>
              <tbody>
                {daily.map((d) => (
                  <tr key={d.et_date} className="border-t border-[#e9ebed]">
                    <td className="px-4 py-2">{formatDate(d.et_date)}</td>
                    <td className="px-4 py-2 text-right">{d.points.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
