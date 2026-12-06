import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { DagCanvas, sharedByShown } from './dag-canvas';
import type { Graph } from '@/lib/pool-dag';

const graph: Graph = {
  nodes: [
    { id: 'a', label: 'close', kind: 'field', state: 'computed', shared_count: 3, output_of: null },
    { id: 'b', label: 'rank(close)', kind: 'output', state: 'failed', shared_count: 1, output_of: 1 },
    { id: 'c', label: 'output #2', kind: 'output', state: 'waiting', shared_count: 1, output_of: 2 },
  ],
  edges: [['a', 'b'], ['a', 'c']],
};

function setup(selectedId: string | null = null) {
  const onSelect = vi.fn();
  render(<DagCanvas graph={graph} selectedId={selectedId} onSelect={onSelect} highlightShared />);
  return { onSelect, zoom: () => screen.getByTestId('dag-zoom').textContent };
}

const node = (id: string) => document.querySelector(`[data-node-id="${id}"]`) as Element;

describe('DagCanvas', () => {
  it('zoom buttons change scale', () => {
    const { zoom } = setup();
    expect(zoom()).toBe('100%');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    expect(zoom()).toBe('120%');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom out' }));
    expect(zoom()).toBe('100%');
  });

  it('zoom is clamped to 20%-300%', () => {
    const { zoom } = setup();
    for (let i = 0; i < 20; i += 1) fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    expect(zoom()).toBe('300%');
    for (let i = 0; i < 40; i += 1) fireEvent.click(screen.getByRole('button', { name: 'Zoom out' }));
    expect(zoom()).toBe('20%');
  });

  it('fit resets to fit', () => {
    const { zoom } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    fireEvent.click(screen.getByRole('button', { name: 'Fit' }));
    expect(zoom()).toBe('100%');
  });

  it('wheel zooms around the pointer', () => {
    const { zoom } = setup();
    const svg = screen.getByRole('group', { name: 'DAG graph' });
    const viewport = screen.getByTestId('dag-viewport');
    const before = viewport.getAttribute('transform');
    fireEvent.wheel(svg, { deltaY: -100, clientX: 10, clientY: 10 });
    expect(zoom()).not.toBe('100%');
    expect(viewport.getAttribute('transform')).not.toBe(before);
  });

  it('click selects a node, click on empty space clears', () => {
    const { onSelect } = setup();
    fireEvent.click(node('b'));
    expect(onSelect).toHaveBeenCalledWith('b');
    fireEvent.click(screen.getByRole('group', { name: 'DAG graph' }));
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it('drag does not trigger node select', () => {
    const { onSelect } = setup();
    const svg = screen.getByRole('group', { name: 'DAG graph' });
    const viewport = screen.getByTestId('dag-viewport');
    const before = viewport.getAttribute('transform');
    fireEvent.mouseDown(node('b'), { clientX: 10, clientY: 10 });
    fireEvent.mouseMove(svg, { clientX: 60, clientY: 40 });
    fireEvent.mouseUp(svg, { clientX: 60, clientY: 40 });
    fireEvent.click(node('b'));
    expect(onSelect).not.toHaveBeenCalled();
    expect(viewport.getAttribute('transform')).not.toBe(before);
  });

  it('highlights edges of the selected node', () => {
    setup('b');
    expect(node('b')).toHaveAttribute('data-selected', 'true');
    const edges = document.querySelectorAll('[data-edge]');
    const active = [...edges].filter((e) => e.getAttribute('data-active') === 'true');
    expect(active.map((e) => e.getAttribute('data-edge'))).toEqual(['a>b']);
  });

  it('keyboard Enter selects a node', () => {
    const { onSelect } = setup();
    fireEvent.keyDown(node('c'), { key: 'Enter' });
    expect(onSelect).toHaveBeenCalledWith('c');
  });

  it('sharedByShown counts nodes reached by at least two drawn outputs', () => {
    expect([...sharedByShown(graph)]).toEqual(['a']);
  });
});
