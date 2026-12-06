'use client';

import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import { queryKeys } from '@/lib/query-keys';

export interface CurrentUser {
  id: number;
  username: string;
  email: string;
  roles: string[];
}

export interface CurrentUserState {
  user: CurrentUser | null;
  isLoading: boolean;
}

export function useCurrentUser(): CurrentUserState {
  const { data, isLoading } = useQuery({
    queryKey: queryKeys.currentUser(),
    queryFn: () => api.GET('/api/v1/auth/me').then(unwrap),
  });

  return {
    user: data
      ? {
          id: data.id,
          username: data.username,
          email: data.email,
          roles: data.roles ?? [],
        }
      : null,
    isLoading,
  };
}

