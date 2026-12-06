import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { StatusBadge } from './status-badge';

describe('StatusBadge', () => {
  it('hiện trạng thái alpha', () => {
    render(<StatusBadge status="draft" />);
    expect(screen.getByText('draft')).toBeInTheDocument();
  });

  it('phủ cả ba enum: AlphaStatus, SimulationStatus, rank_status', () => {
    const all = [
      'draft', 'active', 'archived', 'submitted',
      'pending', 'running', 'completed', 'failed', 'cancelled',
    ];
    for (const s of all) {
      const { unmount } = render(<StatusBadge status={s} />);
      expect(screen.getByText(s)).toBeInTheDocument();
      unmount();
    }
  });

  it('trạng thái lạ vẫn hiện chữ chứ không rỗng -- rank_status là string tự do', () => {
    render(<StatusBadge status="một-trạng-thái-chưa-biết" />);
    expect(screen.getByText('một-trạng-thái-chưa-biết')).toBeInTheDocument();
  });
});
