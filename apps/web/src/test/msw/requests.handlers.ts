import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type RequestDetail = components['schemas']['RequestDetail'];
type RequestListResponse = components['schemas']['RequestListResponse'];

export const requestDetailFixture: RequestDetail = {
  id: 51443,
  subject: 'OS Testing Status stuck at "4 Pending"',
  description: 'Hi WorldQuant Brain Support team,\nplease check my alpha.',
  help_type: 'bug',
  category: 'Alphas / Super alphas',
  status: 'solved',
  priority: null,
  requester_id: 7,
  requester_username: 'anh',
  requester_name: 'Pham Thi Minh Anh',
  assignee_username: 'tt54788',
  created_at: '2026-09-16T03:44:00Z',
  updated_at: '2026-10-02T02:52:00Z',
  last_activity_at: '2026-10-02T02:52:00Z',
  attachments: [
    {
      id: 1, filename: 'board.png', content_type: 'image/png', size_bytes: 51200,
      created_at: '2026-09-16T03:44:00Z', url: '/api/v1/requests/51443/attachments/1',
    },
  ],
  comments: [
    {
      id: 5, author_id: 3, author_username: 'tt54788', author_name: 'TT54788', is_staff: true,
      body: 'Dear user, thank you for the detailed report.', created_at: '2026-10-02T02:52:00Z',
      attachments: [],
    },
  ],
};

export const requestListFixture: RequestListResponse = {
  items: [
    {
      id: 51443, subject: 'OS Testing Status stuck at "4 Pending"', status: 'solved',
      created_at: '2026-09-16T03:44:00Z', last_activity_at: '2026-10-02T02:52:00Z',
    },
    {
      id: 51444, subject: 'Second request', status: 'open',
      created_at: '2026-09-20T03:44:00Z', last_activity_at: '2026-09-21T02:52:00Z',
    },
  ],
  total: 2, page: 1, size: 20, pages: 1,
};

export const requestsHandlers = [
  http.get('*/api/v1/requests', () => HttpResponse.json(requestListFixture)),
  http.get('*/api/v1/requests/:id', ({ params }) =>
    params.id === '404'
      ? HttpResponse.json({ detail: 'Request not found' }, { status: 404 })
      : HttpResponse.json({ ...requestDetailFixture, id: Number(params.id) }),
  ),
];
