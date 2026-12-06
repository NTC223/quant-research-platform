import { Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { afterEach, describe, expect, it } from 'vitest';

import { isCodeActive, toggleCode } from './code-action';

const editors: Editor[] = [];
afterEach(() => {
  while (editors.length) editors.pop()?.destroy();
});

const html = (editor: Editor) => editor.getHTML().replace(/<p><\/p>$/, '');

function makeEditor(html: string) {
  const editor = new Editor({ element: document.createElement('div'), extensions: [StarterKit], content: html });
  editors.push(editor);
  return editor;
}

describe('toggleCode', () => {
  it('có vùng chọn -> inline code đúng đoạn đó, phần còn lại giữ nguyên', () => {
    const editor = makeEditor('<p>hello world</p>');
    editor.commands.setTextSelection({ from: 1, to: 6 });
    expect(isCodeActive(editor)).toBe(false);
    toggleCode(editor);
    expect(html(editor)).toBe('<p><code>hello</code> world</p>');
    expect(isCodeActive(editor)).toBe(true);
  });

  it('bấm lần nữa trên đúng đoạn đó -> bỏ inline code', () => {
    const editor = makeEditor('<p><code>hello</code> world</p>');
    editor.commands.setTextSelection({ from: 1, to: 6 });
    toggleCode(editor);
    expect(html(editor)).toBe('<p>hello world</p>');
  });

  it('con trỏ trống -> code block', () => {
    const editor = makeEditor('<p>hello world</p>');
    editor.commands.setTextSelection(3);
    toggleCode(editor);
    expect(html(editor)).toBe('<pre><code>hello world</code></pre>');
  });

  it('vùng chọn nằm trong code block -> tắt code block (không thử inline code)', () => {
    const editor = makeEditor('<pre><code>hello world</code></pre>');
    editor.commands.setTextSelection({ from: 1, to: 6 });
    toggleCode(editor);
    expect(html(editor)).toBe('<p>hello world</p>');
  });
});
