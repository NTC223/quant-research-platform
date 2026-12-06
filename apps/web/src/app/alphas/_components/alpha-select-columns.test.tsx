import { fireEvent, render, screen } from '@testing-library/react';
import React, { useRef } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { AlphaSelectColumns, DEFAULT_VISIBLE_COLUMNS } from './alpha-select-columns';

function checkboxRow(label: string): HTMLElement {
  const el = screen.getByText(label).closest('.ui.checkbox, .ui.checked.checkbox');
  if (!el) throw new Error(`không tìm thấy checkbox cho nhãn "${label}"`);
  return el as HTMLElement;
}

function Harness({
  open,
  value,
  onApply,
  onClose,
}: {
  open: boolean;
  value: Set<string>;
  onApply: (next: Set<string>) => void;
  onClose: () => void;
}) {
  const anchorRef = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button ref={anchorRef} type="button">
        anchor
      </button>
      <AlphaSelectColumns open={open} anchorRef={anchorRef} value={value} onApply={onApply} onClose={onClose} />
    </>
  );
}

describe('AlphaSelectColumns — popup "Select Columns" (DOM thật user gửi 2026-09-14)', () => {
  it('không render gì khi open=false', () => {
    const { container } = render(
      <Harness open={false} value={DEFAULT_VISIBLE_COLUMNS} onApply={() => {}} onClose={() => {}} />,
    );
    expect(container.querySelector('.selectColumns')).toBeNull();
  });

  it('render đủ 4 nhóm thật (Summary/Properties/Settings/Performance) và đúng trạng thái checked mặc định', () => {
    render(<Harness open value={DEFAULT_VISIBLE_COLUMNS} onApply={() => {}} onClose={() => {}} />);

    expect(screen.getByText('Summary')).toBeInTheDocument();
    expect(screen.getByText('Properties')).toBeInTheDocument();
    expect(screen.getByText('Settings')).toBeInTheDocument();
    expect(screen.getByText('Performance')).toBeInTheDocument();

    expect(checkboxRow('ID')).toHaveClass('checked');
    expect(checkboxRow('Book Size')).toHaveClass('checked');
    expect(checkboxRow('Category')).not.toHaveClass('checked');
  });

  it('bấm checkbox chỉ đổi DRAFT, chưa gọi onApply', () => {
    const onApply = vi.fn();
    render(<Harness open value={DEFAULT_VISIBLE_COLUMNS} onApply={onApply} onClose={() => {}} />);

    fireEvent.click(checkboxRow('ID'));
    expect(onApply).not.toHaveBeenCalled();
  });

  it('bấm Apply thì gọi onApply với draft đã đổi, rồi đóng popup', () => {
    const onApply = vi.fn();
    const onClose = vi.fn();
    render(<Harness open value={DEFAULT_VISIBLE_COLUMNS} onApply={onApply} onClose={onClose} />);

    fireEvent.click(checkboxRow('ID'));
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));

    expect(onApply).toHaveBeenCalledTimes(1);
    const applied = onApply.mock.calls[0][0] as Set<string>;
    expect(applied.has('alphaId')).toBe(false);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('bấm dấu × thì đóng popup, KHÔNG gọi onApply (bỏ draft)', () => {
    const onApply = vi.fn();
    const onClose = vi.fn();
    render(<Harness open value={DEFAULT_VISIBLE_COLUMNS} onApply={onApply} onClose={onClose} />);

    fireEvent.click(checkboxRow('ID'));
    fireEvent.click(screen.getByText('×'));

    expect(onApply).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('bấm Reset thì draft quay về đúng bộ mặc định thật (không tự đóng/apply)', () => {
    const onApply = vi.fn();
    const onClose = vi.fn();
    const customValue = new Set(['name']);
    render(<Harness open value={customValue} onApply={onApply} onClose={onClose} />);

    fireEvent.click(screen.getByRole('button', { name: 'Reset' }));

    expect(checkboxRow('ID')).toHaveClass('checked');
    expect(onApply).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('bung ra BÊN CẠNH nút trigger (top ~= trigger.top, left ~= trigger.right) -- không tụt xuống dưới', () => {
    function Anchored() {
      const anchorRef = useRef<HTMLButtonElement>(null);
      return (
        <>
          <button ref={anchorRef} type="button" style={{ position: 'absolute', top: 0, left: 0, width: 0, height: 0 }} />
          <AlphaSelectColumns open anchorRef={anchorRef} value={DEFAULT_VISIBLE_COLUMNS} onApply={() => {}} onClose={() => {}} />
        </>
      );
    }
    HTMLElement.prototype.getBoundingClientRect = vi.fn(() => ({
      top: 200,
      bottom: 236,
      left: 100,
      right: 245,
      width: 145,
      height: 36,
      x: 100,
      y: 200,
      toJSON() {},
    }));

    render(<Anchored />);
    const positioned = document.querySelector('[data-suir-portal="true"] > div') as HTMLElement;
    expect(positioned.style.left).toBe('245px');
    expect(positioned.style.top).toBe('200px');
  });
});
