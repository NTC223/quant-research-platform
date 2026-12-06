import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { CommunityBreadcrumb } from './community-breadcrumb';

describe('CommunityBreadcrumb', () => {
  it('segment có href render thành link, segment cuối không có href là text (trang hiện tại)', () => {
    render(
      <CommunityBreadcrumb
        segments={[
          { label: 'WorldQuant BRAIN', href: '/' },
          { label: 'Community', href: '/community' },
          { label: 'General Discussion' },
        ]}
      />,
    );
    expect(screen.getByRole('link', { name: 'WorldQuant BRAIN' })).toHaveAttribute('href', '/');
    expect(screen.getByRole('link', { name: 'Community' })).toHaveAttribute('href', '/community');
    expect(screen.getByText('General Discussion').closest('a')).toBeNull();
  });

  it('render "right" slot khi có truyền vào', () => {
    render(
      <CommunityBreadcrumb segments={[{ label: 'Community' }]} right={<input placeholder="Search" />} />,
    );
    expect(screen.getByPlaceholderText('Search')).toBeInTheDocument();
  });
});
