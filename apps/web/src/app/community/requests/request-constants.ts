export type RequestStatus = 'open' | 'awaiting_reply' | 'solved';

export type HelpType = 'question' | 'bug' | 'feature';

export const STATUS_LABELS: Record<RequestStatus, string> = {
  open: 'open',
  awaiting_reply: 'awaiting reply',
  solved: 'solved',
};

export const STATUS_FILTER_OPTIONS: { value: '' | RequestStatus; label: string }[] = [
  { value: '', label: 'Any' },
  { value: 'open', label: 'Open' },
  { value: 'awaiting_reply', label: 'Awaiting your reply' },
  { value: 'solved', label: 'Solved' },
];

export const HELP_TYPES: { value: HelpType; label: string }[] = [
  { value: 'question', label: 'I have a question' },
  { value: 'bug', label: 'I want to report a bug' },
  { value: 'feature', label: 'I want to request a feature' },
];

export const CATEGORIES = [
  'IQC',
  'My Account',
  'Becoming a consultant',
  'Compensation',
  'Alphas / Super alphas',
  'BRAIN platform',
  'Competition',
  'Referral Program',
  'Genius Program',
  'Biometrics',
  'Training webinars',
  'Miscellaneous',
] as const;

export function helpTypeLabel(value: string): string {
  const item = HELP_TYPES.find((t) => t.value === value);
  return item ? item.label : value;
}
