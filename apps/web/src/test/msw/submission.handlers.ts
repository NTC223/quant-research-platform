import { http, HttpResponse } from 'msw';

import type { components } from '@/lib/api/schema';

type SubmissionResponse = components['schemas']['SubmissionResponse'];

export const submissionFixture: SubmissionResponse = {
  status: 'submitted',
  os_visible: true,
  validation_result: {
    decision: 'admitted',
    reason: null,
    stage: 2,
    os: { sharpe: 1.5, returns: 0.2 },
    correlation: { max: 0.1, against: null, correlated: [], skipped: false },
    settings_used: {},
    checks: [
      {
        stage: 1,
        name: 'POOL_CORRELATION_IS',
        status: 'pass',
        value: 0.1,
        threshold: 0.7,
        detail: {},
      },
      {
        stage: 2,
        name: 'OS_SHARPE',
        status: 'pass',
        value: 1.5,
        threshold: 0.5,
        detail: {},
      },
    ],
  },
};

export const submissionHandlers = [
  http.get('*/api/v1/alphas/:id/submission', () => HttpResponse.json(submissionFixture)),
];

