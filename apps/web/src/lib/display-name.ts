const MAX_USERNAME = 12;
const MAX_EMAIL_PREFIX = 7;

export function shortDisplayName(user: { username?: string | null; email?: string | null }): string {
  const username = user.username?.trim() ?? '';
  const email = user.email?.trim() ?? '';
  if (username && !username.includes('@')) return username.slice(0, MAX_USERNAME);
  const source = email || username;
  return source.slice(0, MAX_EMAIL_PREFIX);
}
