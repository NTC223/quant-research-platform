import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { queryKeys } from '@/lib/query-keys';
import { server } from '@/test/msw/server';

import {
  useCreateFaqArticle,
  useCreateFaqCategory,
  useDeleteFaqArticle,
  useDeleteFaqCategory,
  useGrantModerator,
  useRevokeModerator,
  useUpdateFaqArticle,
  useUpdateFaqCategory,
} from './admins';

function createWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const wrapper = ({ children }: { children: React.ReactNode }) =>
    React.createElement(QueryClientProvider, { client: qc }, children);
  return { qc, wrapper };
}

describe('admins query mutations cache invalidation', () => {
  it('N1: useGrantModerator và useRevokeModerator invalidate thêm khoá staff-candidates', async () => {
    server.use(
      http.post('*/api/v1/admins/staff', () =>
        HttpResponse.json({ user_id: 10, role: 'moderator' }, { status: 201 }),
      ),
      http.delete('*/api/v1/admins/staff/:id', () =>
        new HttpResponse(null, { status: 204 }),
      ),
    );

    const { qc, wrapper } = createWrapper();
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');

    const { result: grantResult } = renderHook(() => useGrantModerator(), { wrapper });
    await grantResult.current.mutateAsync({ user_id: 10 });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.staff() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.candidatesAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.overview() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.auditLogAll() });

    invalidateSpy.mockClear();

    const { result: revokeResult } = renderHook(() => useRevokeModerator(), { wrapper });
    await revokeResult.current.mutateAsync(10);

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.staff() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.candidatesAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.overview() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.admins.auditLogAll() });
  });

  it('N2: category và article CUD invalidate thêm khoá FAQ phía community', async () => {
    server.use(
      http.post('*/api/v1/admins/faq/categories', () =>
        HttpResponse.json({ id: 1, name: 'Cat', slug: 'cat' }, { status: 201 }),
      ),
      http.patch('*/api/v1/admins/faq/categories/:id', () =>
        HttpResponse.json({ id: 1, name: 'Cat Renamed', slug: 'cat' }),
      ),
      http.delete('*/api/v1/admins/faq/categories/:id', () =>
        new HttpResponse(null, { status: 204 }),
      ),
      http.post('*/api/v1/admins/faq/articles', () =>
        HttpResponse.json({ id: 10, title: 'Art', slug: 'art' }, { status: 201 }),
      ),
      http.patch('*/api/v1/admins/faq/articles/:id', () =>
        HttpResponse.json({ id: 10, title: 'Art Updated', slug: 'art' }),
      ),
      http.delete('*/api/v1/admins/faq/articles/:id', () =>
        new HttpResponse(null, { status: 204 }),
      ),
    );

    const { qc, wrapper } = createWrapper();
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');

    const { result: createCat } = renderHook(() => useCreateFaqCategory(), { wrapper });
    await createCat.current.mutateAsync({ name: 'Cat', sort_order: 0 });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategories() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategoryAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqArticleAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqPromotedArticles() });

    invalidateSpy.mockClear();

    const { result: updateCat } = renderHook(() => useUpdateFaqCategory(), { wrapper });
    await updateCat.current.mutateAsync({ id: 1, body: { name: 'Cat Renamed' } });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategories() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategoryAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqArticleAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqPromotedArticles() });

    invalidateSpy.mockClear();

    const { result: deleteCat } = renderHook(() => useDeleteFaqCategory(), { wrapper });
    await deleteCat.current.mutateAsync(1);

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategories() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategoryAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqArticleAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqPromotedArticles() });

    invalidateSpy.mockClear();

    const { result: createArt } = renderHook(() => useCreateFaqArticle(), { wrapper });
    await createArt.current.mutateAsync({
      category_id: 1,
      title: 'Art',
      body: 'Content',
      read_minutes: 1,
      is_promoted: false,
      sort_order: 0,
    });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategories() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategoryAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqArticleAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqPromotedArticles() });

    invalidateSpy.mockClear();

    const { result: updateArt } = renderHook(() => useUpdateFaqArticle(), { wrapper });
    await updateArt.current.mutateAsync({ id: 10, body: { title: 'Art Updated' } });

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategories() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategoryAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqArticleAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqPromotedArticles() });

    invalidateSpy.mockClear();

    const { result: deleteArt } = renderHook(() => useDeleteFaqArticle(), { wrapper });
    await deleteArt.current.mutateAsync(10);

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategories() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqCategoryAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqArticleAll() });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: queryKeys.community.faqPromotedArticles() });
  });
});
