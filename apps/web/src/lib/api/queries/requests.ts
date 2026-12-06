import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import type { RequestStatus } from '@/app/community/requests/request-constants';
import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';
import { queryKeys } from '@/lib/query-keys';

import {
  type AddCommentValues,
  type CreateRequestValues,
  addRequestComment,
  createRequest,
} from '../requests-upload';

export type RequestDetail = components['schemas']['RequestDetail'];
export type RequestListResponse = components['schemas']['RequestListResponse'];
export type RequestCommentResponse = components['schemas']['RequestCommentResponse'];
export type RequestSummary = components['schemas']['RequestSummary'];

function compact<T extends object>(params: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== ''),
  ) as Partial<T>;
}

export interface MyRequestsParams {
  status?: RequestStatus | '';
  q?: string;
  page: number;
  size: number;
}

export function useMyRequests(params: MyRequestsParams) {
  const query = compact(params);
  return useQuery({
    queryKey: queryKeys.requests.list(query),
    queryFn: () =>
      api.GET('/api/v1/requests', { params: { query: query as never } }).then(unwrap),
  });
}

export function useRequest(id: number) {
  return useQuery({
    queryKey: queryKeys.requests.detail(id),
    queryFn: () =>
      api
        .GET('/api/v1/requests/{request_id}', { params: { path: { request_id: id } } })
        .then(unwrap),
    enabled: typeof id === 'number' && !Number.isNaN(id) && id > 0,
  });
}

export type CreateRequestArgs = {
  values: CreateRequestValues;
  files: File[];
};

export function useCreateRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (args: CreateRequestArgs) => createRequest(args.values, args.files),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.requests.all() });
    },
  });
}

export type AddCommentArgs = {
  values: AddCommentValues;
  files: File[];
};

export function useAddRequestComment(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (args: AddCommentArgs) => addRequestComment(id, args.values, args.files),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.requests.all() });
      qc.invalidateQueries({ queryKey: queryKeys.admins.requestsAll() });
    },
  });
}
