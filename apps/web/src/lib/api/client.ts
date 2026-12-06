import createClient from 'openapi-fetch';

import { ApiError, codeFrom, detailFrom } from './errors';
import type { paths } from './schema';
import { phienDaHetHan, THONG_BAO_HET_PHIEN, veTrangDangNhap } from './session';

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? '';

async function fetchNhanBietHetPhien(request: Request): Promise<Response> {
  try {
    return await globalThis.fetch(request);
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    if (await phienDaHetHan(API_BASE_URL)) {
      veTrangDangNhap();
      throw new ApiError(401, THONG_BAO_HET_PHIEN);
    }
    throw err;
  }
}

export const api = createClient<paths>({ baseUrl: API_BASE_URL, fetch: fetchNhanBietHetPhien });

if (process.env.NODE_ENV === 'development') {
  api.use({
    onRequest({ request }) {
      const devIdentity = process.env.NEXT_PUBLIC_DEV_IDENTITY;
      if (devIdentity) {
        request.headers.set('X-User', devIdentity);
      }
      return request;
    },
  });
}

export async function unwrap<T>(result: {
  data?: T;
  error?: unknown;
  response: Response;
}): Promise<T> {
  if (result.error !== undefined) {
    throw new ApiError(
      result.response.status,
      detailFrom(result.error, result.response.status),
      codeFrom(result.error),
    );
  }
  if (result.data === undefined) {
    return undefined as T;
  }
  return result.data;
}
