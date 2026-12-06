import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';
import { queryKeys } from '@/lib/query-keys';

export type SubmissionResponse = components['schemas']['SubmissionResponse'];
export type ValidationResult = components['schemas']['ValidationResult'];

export function useSubmission(alphaId: number) {
  return useQuery({
    queryKey: queryKeys.submission.detail(alphaId),
    queryFn: () =>
      api
        .GET('/api/v1/alphas/{alpha_id}/submission', {
          params: { path: { alpha_id: alphaId } },
        })
        .then(unwrap),
  });
}

export function useSubmitAlpha() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (alphaId: number) =>
      api
        .POST('/api/v1/alphas/{alpha_id}/submit', {
          params: { path: { alpha_id: alphaId } },
        })
        .then(unwrap),
    onSuccess: (_data, alphaId) => {
      void qc.invalidateQueries({ queryKey: queryKeys.submission.detail(alphaId) });
      void qc.invalidateQueries({ queryKey: queryKeys.alphas.detail(alphaId) });
    },
  });
}
