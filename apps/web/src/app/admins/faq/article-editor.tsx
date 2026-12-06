'use client';

import React, { useState } from 'react';

import { CommunityMarkdown } from '@/app/community/community-markdown';
import { RichTextEditor } from '@/app/community/rich-text-editor';
import type { components } from '@/lib/api/schema';

type AdminCategoryResponse = components['schemas']['AdminCategoryResponse'];
type AdminArticleDetailResponse = components['schemas']['AdminArticleDetailResponse'];
type ArticleCreate = components['schemas']['ArticleCreate'];
type ArticleUpdate = components['schemas']['ArticleUpdate'];

export interface ArticleEditorProps {
  categories: AdminCategoryResponse[];
  article?: AdminArticleDetailResponse | null;
  defaultCategoryId?: number | null;
  isLead: boolean;
  defaultAuthor?: string;
  onSave: (data: ArticleCreate | ArticleUpdate) => Promise<void>;
  onDelete?: (id: number) => Promise<void>;
  onCancel: () => void;
  isSaving?: boolean;
}

export function ArticleEditor({
  categories,
  article,
  defaultCategoryId,
  isLead,
  defaultAuthor = '',
  onSave,
  onDelete,
  onCancel,
  isSaving = false,
}: ArticleEditorProps) {
  const [title, setTitle] = useState(article?.title ?? '');
  const [slug, setSlug] = useState(article?.slug ?? '');
  const [categoryId, setCategoryId] = useState<number>(
    article?.category_id ?? defaultCategoryId ?? (categories[0]?.id ?? 1),
  );
  const [body, setBody] = useState(article?.body ?? '');
  const [authorLabel, setAuthorLabel] = useState(article?.author_label ?? defaultAuthor);
  const [readMinutes, setReadMinutes] = useState(article?.read_minutes ?? 1);
  const [isPromoted, setIsPromoted] = useState(Boolean(article?.is_promoted));
  const [tab, setTab] = useState<'write' | 'preview'>('write');
  const [confirmDelete, setConfirmDelete] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !body.trim()) return;

    if (article) {
      const updatePayload: ArticleUpdate = {
        title: title.trim(),
        category_id: categoryId,
        body: body.trim(),
        read_minutes: readMinutes,
        is_promoted: isPromoted,
        ...(slug.trim() ? { slug: slug.trim() } : {}),
        ...(authorLabel.trim() ? { author_label: authorLabel.trim() } : {}),
      };
      await onSave(updatePayload);
    } else {
      const createPayload: ArticleCreate = {
        title: title.trim(),
        category_id: categoryId,
        body: body.trim(),
        read_minutes: readMinutes,
        is_promoted: isPromoted,
        sort_order: 0,
        ...(slug.trim() ? { slug: slug.trim() } : {}),
        ...(authorLabel.trim() ? { author_label: authorLabel.trim() } : {}),
      };
      await onSave(createPayload);
    }
  };

  const handleDeleteArticle = async () => {
    if (!article || !onDelete) return;
    await onDelete(article.id);
    setConfirmDelete(false);
  };

  return (
    <div className="rounded border border-[#d8dcde] bg-white p-[16px_20px_20px]">
      <form onSubmit={handleSubmit}>
        <div className="mb-3">
          <label className="mb-1 block text-xs font-semibold text-[#333333]">Title</label>
          <input
            type="text"
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            placeholder="e.g. How is turnover computed?"
          />
        </div>

        <div className="mb-3 grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1 block text-xs font-semibold text-[#333333]">
              Slug <span className="text-xs font-normal text-[#68737d]">(optional)</span>
            </label>
            <input
              type="text"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
              placeholder="e.g. how-is-turnover-computed"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-[#333333]">Category</label>
            <select
              value={categoryId}
              onChange={(e) => setCategoryId(Number(e.target.value))}
              className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            >
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="mb-3">
          <label className="mb-1 block text-xs font-semibold text-[#333333]">Body</label>
          <div className="flex border border-[#d8dcde] border-b-0 rounded-t bg-[#f8f9f9]">
            <button
              type="button"
              className={`px-3.5 py-1.5 text-xs transition-colors ${
                tab === 'write' ? 'bg-white font-semibold text-[#333333]' : 'text-[#68737d] hover:text-[#333333]'
              }`}
              onClick={() => setTab('write')}
            >
              Write
            </button>
            <button
              type="button"
              className={`px-3.5 py-1.5 text-xs transition-colors ${
                tab === 'preview' ? 'bg-white font-semibold text-[#333333]' : 'text-[#68737d] hover:text-[#333333]'
              }`}
              onClick={() => setTab('preview')}
            >
              Preview
            </button>
          </div>

          {tab === 'write' ? (
            <div className="border border-[#d8dcde] rounded-b bg-white">
              <RichTextEditor
                value={body}
                onChange={setBody}
                placeholder="Write the FAQ article content..."
                minHeight="180px"
              />
            </div>
          ) : (
            <div className="min-h-[180px] rounded-b border border-[#d8dcde] bg-white p-4">
              {body.trim() ? (
                <CommunityMarkdown>{body}</CommunityMarkdown>
              ) : (
                <span className="text-xs italic text-[#68737d]">No content to preview</span>
              )}
            </div>
          )}
        </div>

        <div className="mb-4 grid grid-cols-[1fr_120px_140px] items-end gap-3">
          <div>
            <label className="mb-1 block text-xs font-semibold text-[#333333]">Author label</label>
            <input
              type="text"
              value={authorLabel}
              onChange={(e) => setAuthorLabel(e.target.value)}
              className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-[#333333]">Read minutes</label>
            <input
              type="number"
              min={1}
              value={readMinutes}
              onChange={(e) => setReadMinutes(Math.max(1, Number(e.target.value)))}
              className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
            />
          </div>
          <div className="pb-2">
            <label className="inline-flex items-center gap-2 text-sm text-[#333333] cursor-pointer">
              <input
                type="checkbox"
                checked={isPromoted}
                onChange={(e) => setIsPromoted(e.target.checked)}
                className="h-4 w-4 rounded border-[#d8dcde]"
              />
              Promoted
            </label>
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-[#e9ebed] pt-3.5">
          {article && isLead && onDelete ? (
            <button
              type="button"
              className="inline-flex items-center rounded border border-[#e9b6bb] bg-white px-3 py-1.5 text-xs font-medium text-[#cc3340] hover:bg-[#fbe9eb]"
              onClick={() => setConfirmDelete(true)}
            >
              Delete article
            </button>
          ) : (
            <div />
          )}
          <div className="flex gap-2">
            <button
              type="button"
              className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
              onClick={onCancel}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving}
              className="inline-flex items-center rounded border border-[#00b0ff] bg-[#00b0ff] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#0096d9] disabled:opacity-50"
            >
              Save
            </button>
          </div>
        </div>
      </form>

      {confirmDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35">
          <div className="w-[420px] max-w-[92vw] rounded-md bg-white p-[22px_24px] shadow-2xl">
            <h3 className="mb-1 text-[17px] font-semibold text-[#333333]">Delete article?</h3>
            <p className="mb-4 text-xs text-[#68737d]">
              Are you sure you want to delete <b>{article?.title}</b>? This action cannot be undone.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
                onClick={() => setConfirmDelete(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="inline-flex items-center rounded border border-[#e9b6bb] bg-[#cc3340] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#b02a35]"
                onClick={handleDeleteArticle}
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
