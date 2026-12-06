import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { CommunityFooter } from './community-footer';

describe('CommunityFooter', () => {
  it('hiện đúng dòng bản quyền', () => {
    render(<CommunityFooter />);
    expect(screen.getByTestId('community-footer')).toHaveTextContent(
      '© 2026 WorldQuant BRAIN®. All Rights Reserved.',
    );
  });
});
