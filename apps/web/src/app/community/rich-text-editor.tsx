'use client';

import { useEffect, useRef, useState } from 'react';
import { EditorContent, useEditor, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Image from '@tiptap/extension-image';
import { Markdown } from 'tiptap-markdown';
import {
  Bold,
  Image as ImageIcon,
  Italic,
  Link as LinkIcon,
  List,
  ListOrdered,
  Quote,
  SquareCode,
} from 'lucide-react';

import { isCodeActive, toggleCode } from './code-action';
import { imageFilesFrom, uploadImage } from './upload-image';

const CONTENT_CLASSES =
  'px-3 py-2 text-sm leading-relaxed text-[#333333] focus:outline-none ' +
  '[&_h2]:mb-2 [&_h2]:mt-3 [&_h2]:text-lg [&_h2]:font-semibold ' +
  '[&_p]:mb-2 [&_ul]:mb-2 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:mb-2 [&_ol]:list-decimal [&_ol]:pl-5 ' +
  '[&_blockquote]:mb-2 [&_blockquote]:border-l-2 [&_blockquote]:border-[#d8dcde] [&_blockquote]:pl-3 [&_blockquote]:italic [&_blockquote]:text-[#68737d] ' +
  '[&_pre]:mb-2 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-[#f4f5f6] [&_pre]:p-3 [&_pre]:font-mono [&_pre]:text-xs ' +
  '[&_code]:rounded [&_code]:bg-[#f4f5f6] [&_code]:px-1 [&_code]:font-mono [&_code]:text-xs ' +
  '[&_pre_code]:bg-transparent [&_pre_code]:p-0 ' +
  '[&_a]:text-[#1f73b7] [&_a]:underline [&_img]:max-w-full';

declare module '@tiptap/core' {
  interface Storage {
    markdown: { getMarkdown: () => string };
  }
}

function ToolButton({
  label,
  active,
  onClick,
  children,
}: {
  label: string;
  active?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      title={label}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      className={`flex h-7 min-w-7 items-center justify-center rounded px-1.5 text-[#333333] hover:bg-[#f8f9f9] ${active ? 'bg-[#e9ebed]' : ''}`}
    >
      {children}
    </button>
  );
}

function Toolbar({
  editor,
  onOpenLink,
  onPickImage,
}: {
  editor: Editor;
  onOpenLink: () => void;
  onPickImage: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-0.5 border-b border-[#d8dcde] px-2 py-1.5">
      <ToolButton
        label="Heading"
        active={editor.isActive('heading', { level: 2 })}
        onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
      >
        <span className="text-sm font-semibold">T</span>
      </ToolButton>
      <ToolButton
        label="Bold"
        active={editor.isActive('bold')}
        onClick={() => editor.chain().focus().toggleBold().run()}
      >
        <Bold className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
      <ToolButton
        label="Italic"
        active={editor.isActive('italic')}
        onClick={() => editor.chain().focus().toggleItalic().run()}
      >
        <Italic className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
      <span className="mx-1 h-4 w-px bg-[#d8dcde]" aria-hidden="true" />
      <ToolButton
        label="Bulleted list"
        active={editor.isActive('bulletList')}
        onClick={() => editor.chain().focus().toggleBulletList().run()}
      >
        <List className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
      <ToolButton
        label="Numbered list"
        active={editor.isActive('orderedList')}
        onClick={() => editor.chain().focus().toggleOrderedList().run()}
      >
        <ListOrdered className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
      <span className="mx-1 h-4 w-px bg-[#d8dcde]" aria-hidden="true" />
      <ToolButton label="Image" onClick={onPickImage}>
        <ImageIcon className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
      <ToolButton label="Link" active={editor.isActive('link')} onClick={onOpenLink}>
        <LinkIcon className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
      <ToolButton
        label="Quote"
        active={editor.isActive('blockquote')}
        onClick={() => editor.chain().focus().toggleBlockquote().run()}
      >
        <Quote className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
      <ToolButton label="Code" active={isCodeActive(editor)} onClick={() => toggleCode(editor)}>
        <SquareCode className="h-4 w-4" aria-hidden="true" />
      </ToolButton>
    </div>
  );
}

function LinkRow({
  onSubmit,
  onCancel,
}: {
  onSubmit: (url: string) => void;
  onCancel: () => void;
}) {
  const [url, setUrl] = useState('');
  const submit = () => {
    if (url.trim()) onSubmit(url.trim());
  };
  return (
    <div className="flex items-center gap-2 border-b border-[#d8dcde] bg-[#f8f9f9] px-3 py-2 text-sm text-[#333333]">
      <label className="flex items-center gap-2">
        Link:
        <input
          autoFocus
          type="url"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              submit();
            }
          }}
          placeholder="http://"
          className="w-64 rounded border border-[#d8dcde] bg-white px-2 py-0.5 text-sm focus:outline-none"
        />
      </label>
      <button
        type="button"
        onClick={submit}
        className="rounded border border-[#d8dcde] bg-white px-2 py-0.5 hover:bg-[#f8f9f9]"
      >
        OK
      </button>
      <button
        type="button"
        onClick={onCancel}
        className="text-[#1f73b7] hover:underline"
      >
        Cancel
      </button>
    </div>
  );
}

export function RichTextEditor({
  value,
  onChange,
  onFocusChange,
  onUploadingChange,
  placeholder,
  collapsible = false,
  minHeight = '160px',
}: {
  value: string;
  onChange: (markdown: string) => void;
  onFocusChange?: (focused: boolean) => void;
  onUploadingChange?: (uploading: boolean) => void;
  placeholder?: string;
  collapsible?: boolean;
  minHeight?: string;
}) {
  const [focused, setFocused] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [uploads, setUploads] = useState(0);
  const [imageError, setImageError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const insertImagesRef = useRef<(files: File[]) => void>(() => {});

  const editor = useEditor({
    immediatelyRender: false,
    shouldRerenderOnTransaction: true,
    extensions: [
      StarterKit.configure({
        heading: { levels: [2] },
        link: { openOnClick: false, autolink: true },
      }),
      Image,
      Markdown.configure({ html: false, linkify: true, transformPastedText: true }),
    ],
    content: value,
    editorProps: {
      attributes: { class: CONTENT_CLASSES },
      handlePaste: (_view, event) => {
        const files = imageFilesFrom(event.clipboardData);
        if (files.length === 0) return false;
        event.preventDefault();
        insertImagesRef.current(files);
        return true;
      },
      handleDrop: (_view, event, _slice, moved) => {
        if (moved) return false;
        const files = imageFilesFrom(event.dataTransfer);
        if (files.length === 0) return false;
        event.preventDefault();
        insertImagesRef.current(files);
        return true;
      },
    },
    onUpdate: ({ editor: e }) => onChange(e.storage.markdown.getMarkdown()),
    onFocus: () => {
      setFocused(true);
      onFocusChange?.(true);
    },
    onBlur: () => {
      setFocused(false);
      onFocusChange?.(false);
    },
  });

  useEffect(() => {
    if (!editor) return;
    if (editor.storage.markdown.getMarkdown() !== value) {
      editor.commands.setContent(value, { emitUpdate: false });
    }
  }, [value, editor]);

  useEffect(() => {
    if (!editor) return;
    insertImagesRef.current = (files) => {
      setImageError(null);
      for (const file of files) {
        setUploads((n) => n + 1);
        uploadImage(file)
          .then((src) => {
            if (editor.isDestroyed) return;
            editor
              .chain()
              .focus()
              .insertContentAt(editor.state.selection.to, { type: 'image', attrs: { src, alt: file.name } })
              .run();
          })
          .catch((err: unknown) => setImageError(err instanceof Error ? err.message : 'Upload failed'))
          .finally(() => setUploads((n) => n - 1));
      }
    };
  }, [editor]);

  useEffect(() => {
    onUploadingChange?.(uploads > 0);
  }, [uploads, onUploadingChange]);

  if (!editor) return null;

  const submitLink = (url: string) => {
    if (editor.state.selection.empty) {
      editor
        .chain()
        .focus()
        .insertContent({ type: 'text', text: url, marks: [{ type: 'link', attrs: { href: url } }] })
        .run();
    } else {
      editor.chain().focus().setLink({ href: url }).run();
    }
    setLinkOpen(false);
  };

  const cancelLink = () => {
    setLinkOpen(false);
    editor.commands.focus();
  };

  const expanded = !collapsible || focused || linkOpen || uploads > 0 || !editor.isEmpty;

  return (
    <div className="overflow-hidden rounded-md border border-[#d8dcde] bg-white">
      {expanded && (
        <Toolbar
          editor={editor}
          onOpenLink={() => setLinkOpen(true)}
          onPickImage={() => fileInput.current?.click()}
        />
      )}
      <input
        ref={fileInput}
        type="file"
        accept="image/png,image/jpeg,image/gif,image/webp"
        multiple
        aria-label="Upload image"
        className="hidden"
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = '';
          if (files.length > 0) insertImagesRef.current(files);
        }}
      />
      {uploads > 0 && (
        <p role="status" className="border-b border-[#d8dcde] bg-[#f8f9f9] px-3 py-1.5 text-sm text-[#68737d]">
          Uploading image…
        </p>
      )}
      {imageError && (
        <p role="alert" className="border-b border-[#d8dcde] bg-[#fff0f1] px-3 py-1.5 text-sm text-[#cc3340]">
          {imageError}
        </p>
      )}
      {expanded && linkOpen && <LinkRow key="link" onSubmit={submitLink} onCancel={cancelLink} />}
      <div className="relative overflow-y-auto" style={{ height: expanded ? minHeight : '44px' }}>
        {editor.isEmpty && placeholder && !focused && (
          <span className="pointer-events-none absolute left-3 top-2 text-sm text-[#68737d]">
            {placeholder}
          </span>
        )}
        <EditorContent editor={editor} />
      </div>
    </div>
  );
}
