import { QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';

const createRequest = vi.fn();
const addRequestComment = vi.fn();
vi.mock('../requests-upload', () => ({
  createRequest: (...a: unknown[]) => createRequest(...a),
  addRequestComment: (...a: unknown[]) => addRequestComment(...a),
}));

import { useAddRequestComment, useCreateRequest } from './requests';

function wrapper({ children }: { children: React.ReactNode }) {
  return <QueryClientProvider client={makeQueryClient()}>{children}</QueryClientProvider>;
}

const file = new File([new Uint8Array([1])], 'a.png', { type: 'image/png' });

beforeEach(() => {
  createRequest.mockReset();
  addRequestComment.mockReset();
});

describe('hợp đồng mutation: MỘT dạng đối số duy nhất { values, files }', () => {
  it('useCreateRequest chuyển values + files cho createRequest', async () => {
    createRequest.mockResolvedValue({ id: 1 });
    const { result } = renderHook(() => useCreateRequest(), { wrapper });
    const values = { help_type: 'bug', category: 'IQC', subject: 'S', description: 'D' };
    await act(async () => {
      await result.current.mutateAsync({ values, files: [file] });
    });
    expect(createRequest).toHaveBeenCalledWith(values, [file]);
  });

  it('useAddRequestComment chuyển id + values + files cho addRequestComment', async () => {
    addRequestComment.mockResolvedValue({});
    const { result } = renderHook(() => useAddRequestComment(51443), { wrapper });
    await act(async () => {
      await result.current.mutateAsync({ values: { body: 'xin chao', status: 'solved' }, files: [file] });
    });
    expect(addRequestComment).toHaveBeenCalledWith(51443, { body: 'xin chao', status: 'solved' }, [file]);
  });

  it('dạng phẳng / thiếu files bị từ chối ở mức kiểu (kiểm bằng tsc, hàm không được gọi lúc chạy)', () => {
    const { result } = renderHook(() => useAddRequestComment(1), { wrapper });
    const typeOnly = () => {
      // @ts-expect-error dạng phẳng không còn được hỗ trợ: phải là { values, files }
      void result.current.mutateAsync({ body: 'x' });
      // @ts-expect-error thiếu files
      void result.current.mutateAsync({ values: { body: 'x' } });
    };
    expect(typeof typeOnly).toBe('function');
  });
});
