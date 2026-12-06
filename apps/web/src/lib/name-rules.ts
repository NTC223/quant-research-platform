export function sanitizeName(raw: string): string {
  return raw
    .replace(/[^\p{L} ]/gu, '')
    .replace(/ {2,}/g, ' ')
    .replace(/^ /, '');
}

export function isValidName(s: string): boolean {
  return /^\p{L}+(?: \p{L}+)*$/u.test(s);
}
