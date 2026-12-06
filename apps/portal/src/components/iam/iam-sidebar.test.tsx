import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { IamSidebar } from './iam-sidebar';

let mockPathname = '/iam/users';

vi.mock('next/navigation', () => ({
  usePathname: () => mockPathname,
}));

describe('IamSidebar', () => {
  it('/iam/users: link Users co aria-current="page", Groups khong co', () => {
    mockPathname = '/iam/users';
    render(<IamSidebar />);

    const usersLink = screen.getByRole('link', { name: 'Users' });
    const groupsLink = screen.getByRole('link', { name: 'Groups' });

    expect(usersLink).toHaveAttribute('aria-current', 'page');
    expect(groupsLink).not.toHaveAttribute('aria-current');
  });

  it('/iam/groups/Data%20Eng: Groups active', () => {
    mockPathname = '/iam/groups/Data%20Eng';
    render(<IamSidebar />);

    const groupsLink = screen.getByRole('link', { name: 'Groups' });
    const usersLink = screen.getByRole('link', { name: 'Users' });

    expect(groupsLink).toHaveAttribute('aria-current', 'page');
    expect(usersLink).not.toHaveAttribute('aria-current');
  });

  it('/iam/policies/DataEngineerAccess: Policies active, Mo phong khong', () => {
    mockPathname = '/iam/policies/DataEngineerAccess';
    render(<IamSidebar />);

    const policiesLink = screen.getByRole('link', { name: 'Policies' });
    const simulatorLink = screen.getByRole('link', { name: 'Simulator' });

    expect(policiesLink).toHaveAttribute('aria-current', 'page');
    expect(simulatorLink).not.toHaveAttribute('aria-current');
  });
});
