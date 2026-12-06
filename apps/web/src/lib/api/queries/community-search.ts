import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import { queryKeys } from '@/lib/query-keys';

function compact<T extends object>(params: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== ''),
  ) as Partial<T>;
}

export interface SearchParams {
  q: string;
  type?: 'all' | 'articles' | 'community';
  topic_id?: number;
  page?: number;
  size?: number;
}

export function useCommunitySearch(params: SearchParams) {
  const query = { q: params.q, ...compact({ type: params.type, topic_id: params.topic_id, page: params.page, size: params.size }) };
  return useQuery({
    queryKey: queryKeys.community.search(query),
    queryFn: () => api.GET('/api/v1/community/search', { params: { query } }).then(unwrap),
    placeholderData: keepPreviousData,
    enabled: !!params.q.trim(),
  });
}
