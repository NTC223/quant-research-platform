import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ConfirmDialog } from './confirm-dialog';

describe('ConfirmDialog', () => {
  it('hiện title và description', () => {
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={() => {}}
        title="Delete user alice?"
        description="The user loses login access."
        confirmLabel="Delete user"
        onConfirm={() => {}}
      />
    );
    expect(screen.getByText('Delete user alice?')).toBeInTheDocument();
    expect(screen.getByText('The user loses login access.')).toBeInTheDocument();
  });

  it('Huỷ không gọi onConfirm và gọi onOpenChange với false', () => {
    const onConfirm = vi.fn();
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={onOpenChange}
        title="Delete user alice?"
        description="The user loses login access."
        confirmLabel="Delete user"
        onConfirm={onConfirm}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('Xác nhận gọi onConfirm một lần rồi đóng', () => {
    const onConfirm = vi.fn();
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={onOpenChange}
        title="Delete user alice?"
        description="The user loses login access."
        confirmLabel="Delete user"
        onConfirm={onConfirm}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Delete user' }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('vô hiệu hoá nút xác nhận khi pending', () => {
    const onConfirm = vi.fn();
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={() => {}}
        title="Delete user alice?"
        description="The user loses login access."
        confirmLabel="Delete user"
        pending={true}
        onConfirm={onConfirm}
      />
    );
    const confirmBtn = screen.getByRole('button', { name: 'Delete user' });
    expect(confirmBtn).toBeDisabled();
  });
});
