const MISSING = '—';

export function formatMetric(
  value: number | null | undefined,
  kind: 'ratio' | 'percent' | 'permyriad' = 'ratio',
  decimals = 2,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return MISSING;
  }
  if (kind === 'percent') {
    return `${(value * 100).toFixed(decimals)}%`;
  }
  if (kind === 'permyriad') {
    return `${(value * 10000).toFixed(decimals)} bps`;
  }
  return value.toFixed(decimals);
}

export function formatFitnessRating(
  fitness: number | null | undefined,
  existingRating?: string | null,
): string {
  if (existingRating) return existingRating;
  if (fitness === null || fitness === undefined || !Number.isFinite(fitness)) {
    return 'Needs Improvement';
  }
  if (fitness >= 2.5) return 'Spectacular';
  if (fitness >= 2.0) return 'Excellent';
  if (fitness >= 1.5) return 'Good';
  if (fitness >= 1.0) return 'Average';
  return 'Needs Improvement';
}

export function fitnessRatingIconSuffix(rating: string | null | undefined): string {
  switch (rating) {
    case 'Spectacular':
      return 'spectacular';
    case 'Excellent':
      return 'excellent';
    case 'Good':
      return 'good';
    case 'Average':
      return 'average';
    default:
      return 'inferior';
  }
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return MISSING;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toISOString().slice(0, 10);
}
