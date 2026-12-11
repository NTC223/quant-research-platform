export function jitteredRetryDelay(attempt: number): number {
  return Math.random() * Math.min(1000 * 2 ** attempt, 10_000);
}
