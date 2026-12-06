import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';
import { queryKeys } from '@/lib/query-keys';

export type ProfileResponse = components['schemas']['ProfileResponse'];
export type PerformanceResponse = components['schemas']['PerformanceResponse'];
export type BasicUpdate = components['schemas']['BasicUpdate'];
export type LocationUpdate = components['schemas']['LocationUpdate'];
export type EducationUpdate = components['schemas']['EducationUpdate'];
export type EmploymentUpdate = components['schemas']['EmploymentUpdate'];

export function useProfile() {
  return useQuery({
    queryKey: queryKeys.profile.me(),
    queryFn: () => api.GET('/api/v1/profile').then(unwrap),
  });
}

function useSaver<B>(save: (body: B) => Promise<ProfileResponse>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: save,
    onSuccess: (data) => qc.setQueryData(queryKeys.profile.me(), data),
  });
}

export const useSaveBasic = () =>
  useSaver((body: BasicUpdate) => api.PUT('/api/v1/profile/basic', { body }).then(unwrap));
export const useSaveLocation = () =>
  useSaver((body: LocationUpdate) => api.PUT('/api/v1/profile/location', { body }).then(unwrap));
export const useSaveEducation = () =>
  useSaver((body: EducationUpdate) => api.PUT('/api/v1/profile/education', { body }).then(unwrap));
export const useSaveEmployment = () =>
  useSaver((body: EmploymentUpdate) => api.PUT('/api/v1/profile/employment', { body }).then(unwrap));

export function usePerformance() {
  return useQuery({
    queryKey: queryKeys.profile.performance({}),
    queryFn: () => api.GET('/api/v1/profile/performance').then(unwrap),
  });
}
