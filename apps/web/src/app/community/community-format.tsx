import { formatDistanceToNow } from 'date-fns';

const AVATAR_COLORS = [
  'bg-blue-500',
  'bg-teal-500',
  'bg-purple-500',
  'bg-orange-500',
  'bg-pink-500',
  'bg-emerald-500',
];

function avatarColor(username: string): string {
  let hash = 0;
  for (let i = 0; i < username.length; i++) hash = (hash * 31 + username.charCodeAt(i)) | 0;
  return AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length];
}

export function Avatar({
  username,
  sizeClass = 'h-8 w-8 text-xs',
}: {
  username: string;
  sizeClass?: string;
}) {
  return (
    <span
      className={`flex shrink-0 items-center justify-center rounded-full font-semibold text-white ${sizeClass} ${avatarColor(username)}`}
    >
      {username.slice(0, 1).toUpperCase()}
    </span>
  );
}

export function timeAgo(iso: string): string {
  return formatDistanceToNow(new Date(iso), { addSuffix: true });
}

export function countLabel(n: number, singular: string): string {
  return `${n} ${singular}${n === 1 ? '' : 's'}`;
}
