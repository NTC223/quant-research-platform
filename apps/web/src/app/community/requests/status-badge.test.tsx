import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { StatusBadge } from './status-badge';

describe('StatusBadge', () => {
  it.each([
    ['open', 'open'],
    ['awaiting_reply', 'awaiting reply'],
    ['solved', 'solved'],
  ] as const)('%s -> %s', (status, text) => {
    render(<StatusBadge status={status} />);
    expect(screen.getByText(text)).toHaveAttribute('data-status', status);
  });
});
