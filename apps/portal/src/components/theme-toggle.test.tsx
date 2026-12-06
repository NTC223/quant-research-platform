import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ThemeProvider } from 'next-themes';
import { describe, expect, it } from 'vitest';

import { ThemeToggle } from './theme-toggle';

describe('ThemeToggle', () => {
  it('bấm nút đổi theme sáng sang tối và ghi class lên <html>', async () => {
    render(
      <ThemeProvider attribute="class" defaultTheme="light" enableSystem={false}>
        <ThemeToggle />
      </ThemeProvider>
    );
    const btn = await screen.findByRole('button', { name: 'Toggle light/dark theme' });
    fireEvent.click(btn);
    await waitFor(() => expect(document.documentElement).toHaveClass('dark'));
    fireEvent.click(btn);
    await waitFor(() => expect(document.documentElement).not.toHaveClass('dark'));
  });
});
