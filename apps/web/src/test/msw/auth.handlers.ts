import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type UserMeResponse = components['schemas']['UserMeResponse'];

export const userMeFixture: UserMeResponse = {
  id: 7,
  username: 'cong',
  email: 'cong@example.com',
  roles: ['researcher'],
  is_active: true,
  email_verified: true,
  alphas_count: 0,
  simulations_count: 0,
  created_at: '2026-09-04T00:00:00Z',
  updated_at: '2026-09-04T00:00:00Z',
};

export const authHandlers = [
  http.get('*/api/v1/auth/me', () => HttpResponse.json(userMeFixture)),
];
