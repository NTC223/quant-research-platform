import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type AlphaListResponse = components['schemas']['AlphaListResponse'];

export const alphaListFixture: AlphaListResponse = {
  items: [
    {
      id: 1,
      name: 'alpha thử',
      description: null,
      owner_id: 7,
      code: {},
      raw_code: '-ts_rank(close, 20)',
      is_valid: true,
      status: 'draft',
      tags: [],
      metrics: null,
      created_at: '2026-09-04T00:00:00Z',
      updated_at: '2026-09-04T00:00:00Z',
    },
  ],
  total: 1,
  page: 1,
  size: 10,
  pages: 1,
};

export const alphaDetailFixture: components['schemas']['AlphaResponse'] = {
  ...alphaListFixture.items[0],
  description: 'mô tả thử',
  tags: ['momentum'],
};

export const alphasHandlers = [
  http.get('*/api/v1/alphas/', () => HttpResponse.json(alphaListFixture)),
  http.get('*/api/v1/alphas/filter-options', () =>
    HttpResponse.json({
      tag: ['mom', 'value'], universe: ['TOP1000', 'TOP3000'], status: ['draft', 'simulated'],
      neutralization: ['industry'], pasteurization: ['on', 'off'],
      type: ['Regular'], language: ['EXPRESSION'], region: ['USA'],
    })),
  http.get('*/api/v1/alphas/:id', () => HttpResponse.json(alphaDetailFixture)),
  http.patch('*/api/v1/alphas/:id', async ({ request }) => {
    const body = (await request.json()) as Record<string, unknown>;
    return HttpResponse.json({ ...alphaDetailFixture, ...body });
  }),
  http.delete('*/api/v1/alphas/:id', () => new HttpResponse(null, { status: 204 })),
];
