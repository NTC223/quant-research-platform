import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const mockUsePathname = vi.fn();
vi.mock('next/navigation', () => ({
  usePathname: () => mockUsePathname(),
}));

vi.mock('./navbar', () => ({
  Navbar: () => <div data-testid="real-navbar" />,
}));

vi.mock('./community-header', () => ({
  CommunityHeader: () => <div data-testid="community-header" />,
}));

import { ConditionalNavbar } from './conditional-navbar';

describe('ConditionalNavbar', () => {
  it('hiện Navbar dưới /admin như trang thường', () => {
    mockUsePathname.mockReturnValue('/admin');
    render(<ConditionalNavbar />);
    expect(screen.getByTestId('real-navbar')).toBeInTheDocument();
  });

  it('hiện Navbar dưới /admin/users như trang thường', () => {
    mockUsePathname.mockReturnValue('/admin/users');
    render(<ConditionalNavbar />);
    expect(screen.getByTestId('real-navbar')).toBeInTheDocument();
  });

  it('hiện Navbar ở mọi route khác', () => {
    mockUsePathname.mockReturnValue('/simulate');
    render(<ConditionalNavbar />);
    expect(screen.getByTestId('real-navbar')).toBeInTheDocument();
  });

  it('ẩn Navbar chính và hiện CommunityHeader dưới /community', () => {
    mockUsePathname.mockReturnValue('/community');
    render(<ConditionalNavbar />);
    expect(screen.queryByTestId('real-navbar')).toBeNull();
    expect(screen.getByTestId('community-header')).toBeInTheDocument();
  });

  it('ẩn Navbar chính và hiện CommunityHeader dưới route con /community/users/minhanhpt17', () => {
    mockUsePathname.mockReturnValue('/community/users/minhanhpt17');
    render(<ConditionalNavbar />);
    expect(screen.queryByTestId('real-navbar')).toBeNull();
    expect(screen.getByTestId('community-header')).toBeInTheDocument();
  });

  it('ẩn Navbar chính và hiện CommunityHeader dưới /admins', () => {
    mockUsePathname.mockReturnValue('/admins');
    render(<ConditionalNavbar />);
    expect(screen.queryByTestId('real-navbar')).toBeNull();
    expect(screen.getByTestId('community-header')).toBeInTheDocument();
  });

  it('ẩn Navbar chính và hiện CommunityHeader dưới route con /admins/moderation', () => {
    mockUsePathname.mockReturnValue('/admins/moderation');
    render(<ConditionalNavbar />);
    expect(screen.queryByTestId('real-navbar')).toBeNull();
    expect(screen.getByTestId('community-header')).toBeInTheDocument();
  });
});
