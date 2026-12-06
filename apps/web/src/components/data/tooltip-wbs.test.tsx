import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { TooltipWbs, computeTooltipWbsPosition } from './tooltip-wbs';

function stubRect(el: Element, rect: Partial<DOMRect>) {
  vi.spyOn(el, 'getBoundingClientRect').mockReturnValue({
    left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0, toJSON() {},
    ...rect,
  } as DOMRect);
}

afterEach(() => {
  vi.restoreAllMocks();
  window.dispatchEvent(new CustomEvent('tooltip-wbs:open', { detail: null }));
});

describe('TooltipWbs', () => {
  it('mặc định chỉ hiện chấm, chưa hiện popup', () => {
    render(<TooltipWbs id="margin" />);
    expect(document.querySelector('.tooltip-wbs__btn')).toBeInTheDocument();
    expect(document.querySelector('.tooltip-wbs__content')).not.toBeInTheDocument();
  });

  it('bấm vào chấm thì hiện popup đúng header/description/link đã đăng ký', () => {
    render(<TooltipWbs id="fitness" />);
    fireEvent.click(document.querySelector('.tooltip-wbs__btn')!);

    expect(screen.getByText('Fitness')).toBeInTheDocument();
    expect(screen.getByText(/Hybrid metric/)).toBeInTheDocument();
    expect(screen.getByText('Learn more >')).toBeInTheDocument();
    expect(document.querySelector('.tooltip-wbs__content-header--full')).not.toBeInTheDocument();
  });

  it('id chưa có nội dung: chấm vẫn hiện, bấm không làm gì, không vỡ trang', () => {
    render(<TooltipWbs id="chua-co-noi-dung" />);
    const dot = document.querySelector('.tooltip-wbs__btn')!;
    expect(() => fireEvent.click(dot)).not.toThrow();
    expect(document.querySelector('.tooltip-wbs__content')).not.toBeInTheDocument();
  });

  it('không có link (language) thì header mang modifier --full', () => {
    render(<TooltipWbs id="language" />);
    fireEvent.click(document.querySelector('.tooltip-wbs__btn')!);
    expect(document.querySelector('.tooltip-wbs__content-header--full')).toBeInTheDocument();
    expect(screen.queryByText('Learn more >')).not.toBeInTheDocument();
  });

  it('bấm lại đúng chấm đang mở thì đóng popup (toggle)', () => {
    render(<TooltipWbs id="margin" />);
    const dot = document.querySelector('.tooltip-wbs__btn')!;
    fireEvent.click(dot);
    expect(document.querySelector('.tooltip-wbs__content')).toBeInTheDocument();
    fireEvent.click(dot);
    expect(document.querySelector('.tooltip-wbs__content')).not.toBeInTheDocument();
  });

  it('bấm ra ngoài (ngoài chấm và popup) thì tự đóng', () => {
    render(
      <>
        <TooltipWbs id="margin" />
        <div data-testid="noi-khac" />
      </>,
    );
    fireEvent.click(document.querySelector('.tooltip-wbs__btn')!);
    expect(document.querySelector('.tooltip-wbs__content')).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByTestId('noi-khac'), { clientX: 999, clientY: 999 });
    expect(document.querySelector('.tooltip-wbs__content')).not.toBeInTheDocument();
  });

  it('rê chuột ra xa cả chấm và popup thì tự đóng', () => {
    render(<TooltipWbs id="margin" />);
    const dot = document.querySelector('.tooltip-wbs__btn')!;
    stubRect(dot, { left: 100, top: 100, right: 106, bottom: 106 });
    act(() => {
      fireEvent.click(dot);
    });

    const popup = document.querySelector('.popup.tooltip-wbs')!;
    stubRect(popup, { left: 50, top: 0, right: 325, bottom: 90 });

    act(() => {
      fireEvent.mouseMove(document, { clientX: 900, clientY: 900 });
    });
    expect(document.querySelector('.tooltip-wbs__content')).not.toBeInTheDocument();
  });

  it('rê chuột vẫn trong vùng popup thì KHÔNG đóng (dù ra khỏi chấm)', () => {
    render(<TooltipWbs id="margin" />);
    const dot = document.querySelector('.tooltip-wbs__btn')!;
    stubRect(dot, { left: 100, top: 100, right: 106, bottom: 106 });
    act(() => {
      fireEvent.click(dot);
    });

    const popup = document.querySelector('.popup.tooltip-wbs')!;
    stubRect(popup, { left: 50, top: 0, right: 325, bottom: 90 });

    act(() => {
      fireEvent.mouseMove(document, { clientX: 200, clientY: 50 });
    });
    expect(document.querySelector('.tooltip-wbs__content')).toBeInTheDocument();
  });

  it('chỉ một popup mở tại một thời điểm -- mở cái thứ hai thì cái đầu tự đóng', () => {
    render(
      <>
        <TooltipWbs id="margin" />
        <TooltipWbs id="drawdown" />
      </>,
    );
    const [dot1, dot2] = document.querySelectorAll('.tooltip-wbs__btn');
    act(() => {
      fireEvent.click(dot1);
    });
    expect(screen.getByText('Margin')).toBeInTheDocument();

    act(() => {
      fireEvent.click(dot2);
    });
    expect(screen.queryByText('Margin')).not.toBeInTheDocument();
    expect(screen.getByText('Drawdown')).toBeInTheDocument();
  });

  it('trỏ chuột vào chấm khác (dù không bấm) cũng đóng popup đang mở', () => {
    render(
      <>
        <TooltipWbs id="margin" />
        <TooltipWbs id="drawdown" />
      </>,
    );
    const [dot1, dot2] = document.querySelectorAll('.tooltip-wbs__btn');
    stubRect(dot1, { left: 0, top: 0, right: 6, bottom: 6 });
    act(() => {
      fireEvent.click(dot1);
    });
    expect(document.querySelector('.tooltip-wbs__content')).toBeInTheDocument();

    stubRect(dot2, { left: 500, top: 500, right: 506, bottom: 506 });
    act(() => {
      fireEvent.mouseMove(document, { clientX: 503, clientY: 503 });
    });

    expect(document.querySelector('.tooltip-wbs__content')).not.toBeInTheDocument();
  });
});

describe('computeTooltipWbsPosition', () => {
  const rect = (partial: Partial<DOMRect>): DOMRect =>
    ({ left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0, toJSON() {}, ...partial } as DOMRect);

  it('mặc định: phía trên, lệch phải chấm (mép trái popup = vị trí chấm)', () => {
    const pos = computeTooltipWbsPosition(
      rect({ left: 100, top: 200, right: 106, bottom: 206 }),
      { width: 275, height: 83 },
      { width: 1200, height: 800 },
    );
    expect(pos.left).toBe(100);
    expect(pos.top).toBe(200 - 83 - 6);
  });

  it('không đủ chỗ bên phải -> lật sang trái (mép phải popup = mép phải chấm)', () => {
    const pos = computeTooltipWbsPosition(
      rect({ left: 950, top: 200, right: 956, bottom: 206 }),
      { width: 275, height: 83 },
      { width: 1200, height: 800 },
    );
    expect(pos.left).toBe(956 - 275);
  });

  it('không đủ chỗ phía trên -> lật xuống dưới chấm', () => {
    const pos = computeTooltipWbsPosition(
      rect({ left: 100, top: 5, right: 106, bottom: 11 }),
      { width: 275, height: 83 },
      { width: 1200, height: 800 },
    );
    expect(pos.top).toBe(11 + 6);
  });

  it('không để popup trồi ra ngoài viewport bên trái', () => {
    const pos = computeTooltipWbsPosition(
      rect({ left: 2, top: 200, right: 8, bottom: 206 }),
      { width: 275, height: 83 },
      { width: 1200, height: 800 },
    );
    expect(pos.left).toBeGreaterThanOrEqual(8);
  });
});
