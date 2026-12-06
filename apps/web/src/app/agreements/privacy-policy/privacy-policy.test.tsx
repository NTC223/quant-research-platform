import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { SUPPORT_EMAIL } from '@/lib/support';

import PrivacyPolicyPage from './page';

describe('trang /agreements/privacy-policy', () => {
  it('mọi địa chỉ liên hệ là địa chỉ support của dự án, không còn địa chỉ WorldQuant', () => {
    const { container } = render(<PrivacyPolicyPage />);
    const text = container.textContent ?? '';

    expect(text).not.toContain('WQBRAINPrivacy@worldquant.com');
    expect(text).toContain(SUPPORT_EMAIL);
    const emails = new Set(text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}/g));
    expect([...emails]).toEqual([SUPPORT_EMAIL]);
  });
});
