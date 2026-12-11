import { QueryClient } from '@tanstack/react-query';

import { ApiError } from './api/errors';

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry(failureCount, error) {
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
            return false;
          }
          return failureCount < 2;
        },
        retryDelay: (attempt) => Math.random() * Math.min(1000 * 2 ** attempt, 10_000),
      },
    },
  });
}
