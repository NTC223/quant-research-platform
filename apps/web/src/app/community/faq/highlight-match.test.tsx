import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { highlightMatch } from './highlight-match';

describe('highlightMatch', () => {
  it('bọc <mark> quanh phần khớp, không phân biệt hoa/thường', () => {
    render(<div>{highlightMatch('Hello World', 'world')}</div>);
    const mark = screen.getByText('World');
    expect(mark.tagName).toBe('MARK');
  });

  it('trả nguyên văn bản khi query rỗng', () => {
    render(<div>{highlightMatch('Hello World', '')}</div>);
    expect(screen.queryByRole('mark')).not.toBeInTheDocument();
    expect(screen.getByText('Hello World')).toBeInTheDocument();
  });

  it('không throw với ký tự đặc biệt regex trong query (. + * ( ))', () => {
    expect(() => render(<div>{highlightMatch('a+b (c) test', 'a+b (c)')}</div>)).not.toThrow();
    render(<div>{highlightMatch('a+b (c) test', 'a+b (c)')}</div>);
    const mark = screen.getAllByText((_, el) => el?.tagName === 'MARK')[0];
    expect(mark).toBeInTheDocument();
  });
});
