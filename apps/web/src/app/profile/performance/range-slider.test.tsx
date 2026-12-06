import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { RangeSlider } from './range-slider';

function setup(value: [number, number], length = 10) {
  const onChange = vi.fn();
  const onReset = vi.fn();
  render(<RangeSlider length={length} value={value} onChange={onChange} onReset={onReset} />);
  const track = screen.getByTestId('range-track');
  vi.spyOn(track, 'getBoundingClientRect').mockReturnValue({
    left: 0, right: 100, top: 0, bottom: 14, width: 100, height: 14, x: 0, y: 0, toJSON: () => ({}),
  });
  return { onChange, onReset };
}

describe('RangeSlider', () => {
  it('hai tay nắm có role slider, giá trị theo chỉ số ngày', () => {
    setup([2, 7]);
    const start = screen.getByRole('slider', { name: 'Range start' });
    const end = screen.getByRole('slider', { name: 'Range end' });
    expect(start).toHaveAttribute('aria-valuenow', '2');
    expect(end).toHaveAttribute('aria-valuenow', '7');
    expect(end).toHaveAttribute('aria-valuemax', '9');
  });

  it('phím mũi tên dịch từng ngày và không cho hai tay vượt nhau hay ra ngoài biên', () => {
    const { onChange } = setup([0, 9]);
    fireEvent.keyDown(screen.getByRole('slider', { name: 'Range end' }), { key: 'ArrowLeft' });
    expect(onChange).toHaveBeenLastCalledWith(0, 8);
    fireEvent.keyDown(screen.getByRole('slider', { name: 'Range start' }), { key: 'ArrowRight' });
    expect(onChange).toHaveBeenLastCalledWith(1, 9);
    onChange.mockClear();
    fireEvent.keyDown(screen.getByRole('slider', { name: 'Range start' }), { key: 'ArrowLeft' });
    fireEvent.keyDown(screen.getByRole('slider', { name: 'Range end' }), { key: 'ArrowRight' });
    expect(onChange).not.toHaveBeenCalled();
  });

  it('tay phải không đi qua tay trái', () => {
    const { onChange } = setup([4, 4]);
    fireEvent.keyDown(screen.getByRole('slider', { name: 'Range end' }), { key: 'ArrowLeft' });
    fireEvent.keyDown(screen.getByRole('slider', { name: 'Range start' }), { key: 'ArrowRight' });
    expect(onChange).not.toHaveBeenCalled();
  });

  it('kéo tay phải tới giữa thanh thì ngày cuối là ngày thứ 5 (chỉ số 4)', () => {
    const { onChange } = setup([0, 9]);
    fireEvent.mouseDown(screen.getByRole('slider', { name: 'Range end' }), { clientX: 100 });
    fireEvent.mouseMove(window, { clientX: 50 });
    expect(onChange).toHaveBeenLastCalledWith(0, 4);
    fireEvent.mouseUp(window);
    onChange.mockClear();
    fireEvent.mouseMove(window, { clientX: 20 });
    expect(onChange).not.toHaveBeenCalled();
  });

  it('kéo tay trái và kẹp vào biên', () => {
    const { onChange } = setup([0, 9]);
    fireEvent.mouseDown(screen.getByRole('slider', { name: 'Range start' }), { clientX: 0 });
    fireEvent.mouseMove(window, { clientX: 30 });
    expect(onChange).toHaveBeenLastCalledWith(3, 9);
    fireEvent.mouseMove(window, { clientX: 500 });
    expect(onChange).toHaveBeenLastCalledWith(9, 9);
    fireEvent.mouseMove(window, { clientX: -50 });
    expect(onChange).toHaveBeenLastCalledWith(0, 9);
    fireEvent.mouseUp(window);
  });

  it('kéo cả cửa sổ giữ nguyên độ rộng và không ra ngoài biên', () => {
    const { onChange } = setup([2, 5]);
    fireEvent.mouseDown(screen.getByTestId('range-window'), { clientX: 30 });
    fireEvent.mouseMove(window, { clientX: 50 });
    expect(onChange).toHaveBeenLastCalledWith(4, 7);
    fireEvent.mouseMove(window, { clientX: 400 });
    expect(onChange).toHaveBeenLastCalledWith(6, 9);
    fireEvent.mouseMove(window, { clientX: -400 });
    expect(onChange).toHaveBeenLastCalledWith(0, 3);
    fireEvent.mouseUp(window);
  });

  it('nút kính lúp đặt lại vùng xem', () => {
    const { onReset } = setup([2, 5]);
    fireEvent.click(screen.getByRole('button', { name: 'Reset zoom' }));
    expect(onReset).toHaveBeenCalledTimes(1);
  });
});
