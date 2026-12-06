import type { RequestStatus } from '@/app/community/requests/request-constants';
import { api, unwrap } from '@/lib/api/client';
import type { components } from '@/lib/api/schema';

type RequestDetail = components['schemas']['RequestDetail'];
type RequestCommentResponse = components['schemas']['RequestCommentResponse'];

export interface CreateRequestValues {
  help_type: string;
  category: string;
  subject: string;
  description: string;
}

export interface AddCommentValues {
  body: string;
  status?: RequestStatus;
}

export async function createRequest(
  values: CreateRequestValues,
  files: File[],
): Promise<RequestDetail> {
  const result = await api.POST('/api/v1/requests', {
    body: {
      category: values.category as never,
      description: values.description,
      files: [],
      help_type: values.help_type as never,
      subject: values.subject,
    },
    bodySerializer: () => {
      const form = new FormData();
      form.append('help_type', values.help_type);
      form.append('category', values.category);
      form.append('subject', values.subject);
      form.append('description', values.description);
      for (const file of files) {
        form.append('files', file);
      }
      return form;
    },
  });
  return unwrap(result);
}

export async function addRequestComment(
  requestId: number,
  values: AddCommentValues,
  files: File[],
): Promise<RequestCommentResponse> {
  const result = await api.POST('/api/v1/requests/{request_id}/comments', {
    params: { path: { request_id: requestId } },
    body: {
      body: values.body,
      files: [],
      ...(values.status ? { status: values.status } : {}),
    },
    bodySerializer: () => {
      const form = new FormData();
      form.append('body', values.body);
      if (values.status) {
        form.append('status', values.status);
      }
      for (const file of files) {
        form.append('files', file);
      }
      return form;
    },
  });
  return unwrap(result);
}
