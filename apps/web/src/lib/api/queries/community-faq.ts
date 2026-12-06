import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '@/lib/api/client';
import { queryKeys } from '@/lib/query-keys';

export function useFaqCategories() {
  return useQuery({
    queryKey: queryKeys.community.faqCategories(),
    queryFn: () => api.GET('/api/v1/community/faq/categories').then(unwrap),
  });
}

export function useFaqCategory(categorySlug: string) {
  return useQuery({
    queryKey: queryKeys.community.faqCategory(categorySlug),
    queryFn: () =>
      api
        .GET('/api/v1/community/faq/categories/{category_slug}', {
          params: { path: { category_slug: categorySlug } },
        })
        .then(unwrap),
    enabled: !!categorySlug,
  });
}

export function useFaqArticle(articleSlug: string) {
  return useQuery({
    queryKey: queryKeys.community.faqArticle(articleSlug),
    queryFn: () =>
      api
        .GET('/api/v1/community/faq/articles/{article_slug}', {
          params: { path: { article_slug: articleSlug } },
        })
        .then(unwrap),
    enabled: !!articleSlug,
  });
}

export function useFaqPromotedArticles() {
  return useQuery({
    queryKey: queryKeys.community.faqPromotedArticles(),
    queryFn: () => api.GET('/api/v1/community/faq/promoted-articles').then(unwrap),
  });
}

export function useSiteActivity(limit?: number) {
  return useQuery({
    queryKey: queryKeys.community.siteActivity(limit),
    queryFn: () =>
      api.GET('/api/v1/community/activity', { params: { query: limit ? { limit } : {} } }).then(unwrap),
  });
}
