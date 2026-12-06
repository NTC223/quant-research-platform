import { render, screen, fireEvent } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useDomDropdown } from './use-dom-dropdown';

function Harness() {
  const { open, toggle, ref } = useDomDropdown<HTMLDivElement>();
  return (
    <div ref={ref}>
      <button type="button" onClick={toggle}>trigger</button>
      <div data-testid="menu" className={`menu${open ? ' visible' : ''}`} />
    </div>
  );
}

describe('useDomDropdown', () => {
  it('bấm trigger thì mở, bấm lại thì đóng', () => {
    render(<Harness />);
    expect(screen.getByTestId('menu')).toHaveClass('menu');
    expect(screen.getByTestId('menu')).not.toHaveClass('visible');
    fireEvent.click(screen.getByText('trigger'));
    expect(screen.getByTestId('menu')).toHaveClass('visible');
    fireEvent.click(screen.getByText('trigger'));
    expect(screen.getByTestId('menu')).not.toHaveClass('visible');
  });

  it('bấm ra ngoài thì đóng', () => {
    render(
      <div>
        <Harness />
        <button type="button">outside</button>
      </div>,
    );
    fireEvent.click(screen.getByText('trigger'));
    expect(screen.getByTestId('menu')).toHaveClass('visible');
    fireEvent.mouseDown(screen.getByText('outside'));
    expect(screen.getByTestId('menu')).not.toHaveClass('visible');
  });
});
