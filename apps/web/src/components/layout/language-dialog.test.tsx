import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { LanguageDialog } from './language-dialog';

describe('LanguageDialog', () => {
  it('không hiện gì khi đóng', () => {
    render(<LanguageDialog open={false} onOpenChange={() => {}} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('hiện tiêu đề, dòng cảnh báo và chỉ có English (đang được chọn)', () => {
    render(<LanguageDialog open onOpenChange={() => {}} />);
    expect(screen.getByRole('dialog', { name: 'Language' })).toBeInTheDocument();
    expect(
      screen.getByText('Some content may not be available in your selected language and will remain in English.'),
    ).toBeInTheDocument();
    const options = screen.getAllByRole('radio');
    expect(options).toHaveLength(1);
    expect(options[0]).toHaveAccessibleName('English');
    expect(options[0]).toHaveAttribute('aria-checked', 'true');
  });

  it('Save đóng popup', () => {
    const onOpenChange = vi.fn();
    render(<LanguageDialog open onOpenChange={onOpenChange} />);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('nút đóng (X) và phím Escape cũng đóng popup', () => {
    const onOpenChange = vi.fn();
    render(<LanguageDialog open onOpenChange={onOpenChange} />);
    fireEvent.click(screen.getByRole('button', { name: /Đóng|Close/ }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    onOpenChange.mockClear();
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
