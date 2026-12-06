import { createRef } from 'react';
import { fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { SelectPortalMenu } from './select-portal-menu';

function stubRect(el: Element, rect: Partial<DOMRect>) {
  vi.spyOn(el, 'getBoundingClientRect').mockReturnValue({
    left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0, toJSON() {},
    ...rect,
  } as DOMRect);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('SelectPortalMenu', () => {
  it('open=false thì không render gì', () => {
    const anchorRef = createRef<HTMLButtonElement>();
    const menuRef = createRef<HTMLDivElement>();
    render(<button ref={anchorRef}>x</button>);
    render(
      <SelectPortalMenu
        open={false}
        anchorRef={anchorRef}
        menuRef={menuRef}
        options={[{ value: 'a', label: 'A' }]}
        selectedValue="a"
        onSelect={vi.fn()}
      />,
    );
    expect(document.querySelector('.select-portal__content')).not.toBeInTheDocument();
  });

  it('open=true: render đúng khuôn select-portal__content > ul.select-portal__list > li.select-portal__item, mục đang chọn có modifier --selected', () => {
    const anchorRef = createRef<HTMLButtonElement>();
    const menuRef = createRef<HTMLDivElement>();
    const { container } = render(<button ref={anchorRef}>x</button>);
    stubRect(container.querySelector('button')!, { left: 10, top: 20, right: 110, bottom: 40, width: 100 });

    render(
      <SelectPortalMenu
        open
        anchorRef={anchorRef}
        menuRef={menuRef}
        options={[
          { value: 'a', label: 'A' },
          { value: 'b', label: 'B' },
        ]}
        selectedValue="b"
        onSelect={vi.fn()}
      />,
    );

    const content = document.querySelector('.select-portal__content')!;
    expect(content).toBeInTheDocument();
    const list = content.querySelector('ul.select-portal__list')!;
    expect(list).toBeInTheDocument();
    const items = list.querySelectorAll('li.select-portal__item');
    expect(items).toHaveLength(2);
    expect(items[0]).not.toHaveClass('select-portal__item--selected');
    expect(items[1]).toHaveClass('select-portal__item--selected');
  });

  it('vị trí tính từ getBoundingClientRect của anchor (left/top theo trang, cộng scroll)', () => {
    const anchorRef = createRef<HTMLButtonElement>();
    const menuRef = createRef<HTMLDivElement>();
    const { container } = render(<button ref={anchorRef}>x</button>);
    stubRect(container.querySelector('button')!, { left: 10, top: 20, bottom: 40, width: 100 });

    render(
      <SelectPortalMenu
        open
        anchorRef={anchorRef}
        menuRef={menuRef}
        options={[{ value: 'a', label: 'A' }]}
        selectedValue="a"
        onSelect={vi.fn()}
      />,
    );

    const content = document.querySelector('.select-portal__content') as HTMLElement;
    expect(content.style.position).toBe('absolute');
    expect(content.style.left).toBe('10px');
    expect(content.style.top).toBe('40px');
    expect(content.style.minWidth).toBe('100px');
  });

  it('bấm 1 item gọi onSelect đúng value', () => {
    const anchorRef = createRef<HTMLButtonElement>();
    const menuRef = createRef<HTMLDivElement>();
    render(<button ref={anchorRef}>x</button>);
    const onSelect = vi.fn();

    render(
      <SelectPortalMenu
        open
        anchorRef={anchorRef}
        menuRef={menuRef}
        options={[{ value: 'top1000', label: 'TOP1000' }]}
        selectedValue="top3000"
        onSelect={onSelect}
      />,
    );

    fireEvent.click(document.querySelector('.select-portal__item')!);
    expect(onSelect).toHaveBeenCalledWith('top1000');
  });
});
