import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type ProfileResponse = components['schemas']['ProfileResponse'];
type PerformanceResponse = components['schemas']['PerformanceResponse'];

export const profileFixture: ProfileResponse = {
  public_id: 'MP00007',
  username: 'cong',
  first_name: 'Minh',
  last_name: 'Anh',
  legal_name: 'Pham Thi Minh Anh',
  phone: '+84942364996',
  sms_consent: true,
  gender: 'female',
  photo_url: null,
  show_photo: false,
  show_name: true,
  country: 'Vietnam',
  city: 'Hanoi',
  university: 'Posts and Telecommunications Institute of Technology',
  degree: "Bachelor's Degree",
  graduation_year: 2027,
  major: 'Information Technology',
  gpa: null,
  max_gpa: null,
  is_stem: true,
  is_employed: false,
};

const summary = (counts: number[]): PerformanceResponse['simulated']['summary'] => [
  { key: 'displayed_period', start: '2025-12-15', end: '2026-10-05', count: counts[0] },
  { key: 'yesterday', start: '2026-10-04', end: '2026-10-04', count: counts[1] },
  { key: 'current_period', start: '2026-10-01', end: '2026-10-05', count: counts[2] },
  { key: 'previous_period', start: '2026-09-01', end: '2026-09-30', count: counts[3] },
  { key: 'year_to_date', start: '2026-01-01', end: '2026-10-05', count: counts[4] },
  { key: 'total', start: '2025-12-15', end: '2026-10-05', count: counts[5] },
];

export const performanceFixture: PerformanceResponse = {
  from_date: '2025-12-15',
  to_date: '2026-10-05',
  submitted: { by_day: [{ date: '2026-09-10', count: 1 }], summary: summary([1, 0, 0, 1, 1, 1]) },
  simulated: {
    by_day: [
      { date: '2026-09-10', count: 20 },
      { date: '2026-09-20', count: 25 },
      { date: '2026-10-04', count: 16 },
      { date: '2026-10-05', count: 10 },
    ],
    summary: summary([71, 16, 26, 43, 70, 71]),
  },
};

export const profileHandlers = [
  http.get('*/api/v1/profile/performance', () => HttpResponse.json(performanceFixture)),
  http.get('*/api/v1/profile', () => HttpResponse.json(profileFixture)),
  http.put('*/api/v1/profile/:section', async ({ request }) =>
    HttpResponse.json({ ...profileFixture, ...((await request.json()) as object) }),
  ),
];
