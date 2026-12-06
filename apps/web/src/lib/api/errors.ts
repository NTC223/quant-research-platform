export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly code: string | undefined;

  constructor(status: number, detail: string, code?: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = code;
  }
}

export function detailFrom(body: unknown, status?: number): string {
  if (typeof body === 'object' && body !== null && 'detail' in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === 'string') return d;
    if (
      typeof d === 'object' &&
      d !== null &&
      'message' in d &&
      typeof (d as { message: unknown }).message === 'string'
    ) {
      return (d as { message: string }).message;
    }
    if (Array.isArray(d)) {
      return d
        .map((e) =>
          typeof e === 'object' && e !== null && 'msg' in e
            ? String((e as { msg: unknown }).msg)
            : JSON.stringify(e),
        )
        .join('; ');
    }
  }
  if (typeof body === 'string' && body.trim() !== '') {
    return status ? `HTTP ${status}: ${body}` : body;
  }
  return status ? `Yêu cầu thất bại (HTTP ${status})` : 'Yêu cầu thất bại';
}

export function codeFrom(body: unknown): string | undefined {
  if (typeof body === 'object' && body !== null && 'detail' in body) {
    const d = (body as { detail: unknown }).detail;
    if (
      typeof d === 'object' &&
      d !== null &&
      'error' in d &&
      typeof (d as { error: unknown }).error === 'string'
    ) {
      return (d as { error: string }).error;
    }
  }
  return undefined;
}
