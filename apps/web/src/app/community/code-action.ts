import type { Editor } from '@tiptap/react';

export function toggleCode(editor: Editor): boolean {
  const chain = editor.chain().focus();
  const useBlock = editor.isActive('codeBlock') || editor.state.selection.empty;
  return (useBlock ? chain.toggleCodeBlock() : chain.toggleCode()).run();
}

export function isCodeActive(editor: Editor): boolean {
  return editor.isActive('code') || editor.isActive('codeBlock');
}
