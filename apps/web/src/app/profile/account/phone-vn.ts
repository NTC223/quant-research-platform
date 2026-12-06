const NATIONAL_LEN = 10;
const INTL_PREFIX = '+84';
const INTL_DIGITS = 9;

export function sanitizeVnPhone(raw: string): string {
  const chars = raw.replace(/[^\d+]/g, '');
  if (chars === '') return '';

  if (chars[0] === '+') {
    const rest = chars.slice(1).replace(/\D/g, '');
    const prefix = INTL_PREFIX.slice(1);
    let ok = 0;
    while (ok < prefix.length && ok < rest.length && rest[ok] === prefix[ok]) ok++;
    if (ok < prefix.length && rest.length > ok) return INTL_PREFIX.slice(0, 1 + ok);
    if (ok < prefix.length) return '+' + rest.slice(0, ok);
    return INTL_PREFIX + rest.slice(prefix.length).slice(0, INTL_DIGITS);
  }

  const digits = chars.replace(/\D/g, '');
  if (digits[0] !== '0') return '';
  return digits.slice(0, NATIONAL_LEN);
}

export function phoneGhost(value: string): string {
  if (value.startsWith(INTL_PREFIX)) {
    return 'x'.repeat(Math.max(0, INTL_PREFIX.length + INTL_DIGITS - value.length));
  }
  if (value.startsWith('0')) return 'x'.repeat(Math.max(0, NATIONAL_LEN - value.length));
  return '';
}

export function isCompleteVnPhone(value: string): boolean {
  return /^0\d{9}$/.test(value) || /^\+84\d{9}$/.test(value);
}

export function toE164Vn(value: string): string {
  return value.startsWith('0') ? INTL_PREFIX + value.slice(1) : value;
}
