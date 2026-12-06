import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';
import { queryKeys } from '@/lib/query-keys';

type AlphaUpdate = components['schemas']['AlphaUpdate'];
type AlphaStatus = components['schemas']['AlphaStatus'];

export interface AlphaListParams {
  page: number;
  size: number;
  status_filter?: AlphaStatus;
  submitted?: boolean;
  q?: string;
  sort?: 'created_at' | 'updated_at' | 'name';
  order?: 'asc' | 'desc';
  filters?: string;
}

function compact<T extends object>(params: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== ''),
  ) as Partial<T>;
}

export function useAlphaList(params: AlphaListParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.alphas.list(query),
    queryFn: () => api.GET('/api/v1/alphas/', { params: { query } }).then(unwrap),
  });
}

export function useAlphaFilterOptions() {
  return useQuery({
    queryKey: [...queryKeys.alphas.all(), 'filter-options'],
    queryFn: () => api.GET('/api/v1/alphas/filter-options').then(unwrap) as Promise<Record<string, string[]>>,
  });
}

export function useAlpha(id: number | null) {
  return useQuery({
    queryKey: queryKeys.alphas.detail(id ?? -1),
    queryFn: () =>
      api
        .GET('/api/v1/alphas/{alpha_id}', { params: { path: { alpha_id: id as number } } })
        .then(unwrap),
    enabled: id !== null,
  });
}

export function useUpdateAlpha() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: number; patch: AlphaUpdate }) =>
      api
        .PATCH('/api/v1/alphas/{alpha_id}', {
          params: { path: { alpha_id: id } },
          body: patch,
        })
        .then(unwrap),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.alphas.all() });
      qc.invalidateQueries({ queryKey: queryKeys.alphas.detail(id) });
    },
  });
}
