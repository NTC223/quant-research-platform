export const UNIVERSE_OPTIONS = [
  'TOP3000',
  'TOP2000',
  'TOP1000',
  'TOP500',
  'TOP200',
  'TOPSP500',
] as const;

export type UniverseOption = (typeof UNIVERSE_OPTIONS)[number];

export const DEFAULT_UNIVERSE = 'TOP3000';
