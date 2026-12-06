import { describe, expect, it } from 'vitest';

import { CATEGORIES, HELP_TYPES, STATUS_FILTER_OPTIONS, STATUS_LABELS, helpTypeLabel } from './request-constants';

describe('request-constants', () => {
  it('12 category đúng thứ tự như form Submit a request', () => {
    expect(CATEGORIES).toEqual([
      'IQC', 'My Account', 'Becoming a consultant', 'Compensation', 'Alphas / Super alphas',
      'BRAIN platform', 'Competition', 'Referral Program', 'Genius Program', 'Biometrics',
      'Training webinars', 'Miscellaneous',
    ]);
  });

  it('help type ánh xạ sang giá trị API', () => {
    expect(HELP_TYPES).toEqual([
      { value: 'question', label: 'I have a question' },
      { value: 'bug', label: 'I want to report a bug' },
      { value: 'feature', label: 'I want to request a feature' },
    ]);
    expect(helpTypeLabel('bug')).toBe('I want to report a bug');
    expect(helpTypeLabel('khac')).toBe('khac');
  });

  it('nhãn trạng thái và các lựa chọn lọc', () => {
    expect(STATUS_LABELS).toEqual({ open: 'open', awaiting_reply: 'awaiting reply', solved: 'solved' });
    expect(STATUS_FILTER_OPTIONS).toEqual([
      { value: '', label: 'Any' },
      { value: 'open', label: 'Open' },
      { value: 'awaiting_reply', label: 'Awaiting your reply' },
      { value: 'solved', label: 'Solved' },
    ]);
  });
});
