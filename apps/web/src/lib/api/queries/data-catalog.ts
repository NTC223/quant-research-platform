import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import { queryKeys } from '@/lib/query-keys';

export function useDataFields() {
  return useQuery({
    queryKey: queryKeys.dataFields(),
    queryFn: () => api.GET('/api/v1/data/fields').then(unwrap),
    staleTime: 10 * 60 * 1000,
  });
}
