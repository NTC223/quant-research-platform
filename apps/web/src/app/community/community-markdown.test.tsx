import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { CommunityMarkdown } from './community-markdown';

describe('CommunityMarkdown', () => {
  it('mentions bật: @user thành link nội bộ tới trang người dùng (chữ thường)', () => {
    render(<CommunityMarkdown mentions>{'Chào @Cong nhé'}</CommunityMarkdown>);
    const link = screen.getByRole('link', { name: '@Cong' });
    expect(link).toHaveAttribute('href', '/community/users/cong');
    expect(link).not.toHaveAttribute('target');
  });

  it('mentions tắt (mặc định): @user là chữ thường', () => {
    render(<CommunityMarkdown>{'Chào @cong nhé'}</CommunityMarkdown>);
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('không biến email thành mention', () => {
    render(<CommunityMarkdown mentions>{'mail a@bcd.com'}</CommunityMarkdown>);
    expect(screen.queryByRole('link', { name: '@bcd' })).toBeNull();
  });

  it('không tạo mention bên trong inline code, code block, hoặc link', () => {
    const md = 'a `@incode` b\n\n```\n@inblock\n```\n\n[@inlink](https://x.test)';
    render(<CommunityMarkdown mentions>{md}</CommunityMarkdown>);
    expect(screen.queryByRole('link', { name: '@incode' })).toBeNull();
    expect(screen.queryByRole('link', { name: '@inblock' })).toBeNull();
    const links = screen.getAllByRole('link');
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute('href', 'https://x.test');
  });

  it('vẽ ảnh, bold, inline code, code block', () => {
    const md = '![shot](/api/v1/community/uploads/x.png) **đậm** `code` \n\n```\nblock\n```';
    const { container } = render(<CommunityMarkdown mentions>{md}</CommunityMarkdown>);
    expect(screen.getByRole('img', { name: 'shot' })).toHaveAttribute('src', '/api/v1/community/uploads/x.png');
    expect(screen.getByText('đậm').tagName).toBe('STRONG');
    expect(container.querySelector('p code')?.textContent).toBe('code');
    expect(container.querySelector('pre code')?.textContent).toBe('block\n');
  });

  it('vẽ quote, list, in nghiêng', () => {
    const md = '> trích dẫn\n\n- mục 1\n- mục 2\n\n*nghiêng*';
    const { container } = render(<CommunityMarkdown mentions>{md}</CommunityMarkdown>);
    expect(container.querySelector('blockquote')?.textContent).toContain('trích dẫn');
    expect(container.querySelectorAll('ul li')).toHaveLength(2);
    expect(container.querySelector('em')?.textContent).toBe('nghiêng');
  });
});
