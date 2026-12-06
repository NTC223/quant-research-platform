import { render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams('q=ts_mean'),
  usePathname: () => '/learn/operators',
}));

import { OperatorExplorerContent } from './operator-explorer-content';

describe('/learn/operators?q=', () => {
  it('ô tìm operator được điền sẵn từ ?q= và danh sách đã lọc', () => {
    render(<OperatorExplorerContent />);
    expect(screen.getByPlaceholderText('Search operators')).toHaveValue('ts_mean');
    expect(screen.queryByText(/No search results found/)).not.toBeInTheDocument();
  });
});
