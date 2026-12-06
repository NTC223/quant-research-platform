import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { RowActions } from './row-actions';

describe('RowActions', () => {
  it('mở menu và chọn mục', async () => {
    const onSelect = vi.fn();
    render(
      <RowActions
        label="Actions for alice"
        items={[
          {
            label: 'Delete',
            onSelect,
            destructive: true,
          },
        ]}
      />
    );

    const trigger = screen.getByRole('button', { name: 'Actions for alice' });
    fireEvent.keyDown(trigger, { key: 'Enter' });

    const menuItem = await screen.findByRole('menuitem', { name: 'Delete' });
    fireEvent.click(menuItem);

    expect(onSelect).toHaveBeenCalledTimes(1);
  });
});
