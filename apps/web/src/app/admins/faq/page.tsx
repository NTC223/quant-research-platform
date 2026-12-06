'use client';

import { PageHeader } from '../page-header';
import { formatVnDate, formatVnDateTime, vnDayEnd, vnDayStart } from '@/lib/vn-time';
import React, { useMemo, useState } from 'react';

import {
  useAdminMe,
  useCreateFaqArticle,
  useCreateFaqCategory,
  useDeleteFaqArticle,
  useDeleteFaqCategory,
  useFaqArticles,
  useFaqArticle,
  useFaqCategories,
  useUpdateFaqArticle,
  useUpdateFaqCategory,
} from '@/lib/api/queries/admins';
import type { components } from '@/lib/api/schema';
import { ArticleEditor } from './article-editor';

type AdminCategoryResponse = components['schemas']['AdminCategoryResponse'];
type ArticleCreate = components['schemas']['ArticleCreate'];
type ArticleUpdate = components['schemas']['ArticleUpdate'];

function formatDate(isoString: string | null | undefined): string {
  if (!isoString) return '—';
  const d = new Date(isoString);
  const now = new Date();
  const diffHours = (now.getTime() - d.getTime()) / (1000 * 60 * 60);
  if (diffHours < 24) return 'Updated today';
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays === 1) return 'Updated yesterday';
  if (diffDays < 7) return `Updated ${diffDays} days ago`;
  return `Updated ${formatVnDate(isoString)}`;
}

export default function AdminFaqPage() {
  const { data: adminMe } = useAdminMe();
  const isLead = adminMe?.role === 'lead';

  const { data: categoriesData, isLoading: isCategoriesLoading } = useFaqCategories();
  const categories = useMemo(() => categoriesData?.items || [], [categoriesData?.items]);

  const createCategory = useCreateFaqCategory();
  const updateCategory = useUpdateFaqCategory();
  const deleteCategory = useDeleteFaqCategory();

  const [selectedCategoryId, setSelectedCategoryId] = useState<number | null>(null);
  const [selectedArticleId, setSelectedArticleId] = useState<number | null>(null);
  const [isCreatingArticle, setIsCreatingArticle] = useState(false);

  const [categoryDialogOpen, setCategoryDialogOpen] = useState(false);
  const [categoryDialogMode, setCategoryDialogMode] = useState<'create' | 'edit' | 'move'>('create');
  const [categoryName, setCategoryName] = useState('');
  const [categorySlug, setCategorySlug] = useState('');
  const [categoryDesc, setCategoryDesc] = useState('');
  const [categoryParentId, setCategoryParentId] = useState<number | null>(null);
  const [categoryError, setCategoryError] = useState<string | null>(null);
  const [categoryModalError, setCategoryModalError] = useState<string | null>(null);
  const [confirmDeleteCategory, setConfirmDeleteCategory] = useState(false);

  const activeCategoryId = useMemo(() => {
    if (selectedCategoryId !== null && categories.some((c) => c.id === selectedCategoryId)) {
      return selectedCategoryId;
    }
    return categories[0]?.id ?? null;
  }, [selectedCategoryId, categories]);

  const activeCategory = useMemo(() => {
    return categories.find((c) => c.id === activeCategoryId) || null;
  }, [categories, activeCategoryId]);

  const { data: articlesData, isLoading: isArticlesLoading } = useFaqArticles(activeCategoryId);
  const articles = articlesData?.items || [];

  const { data: articleDetail } = useFaqArticle(selectedArticleId ?? 0);

  const createArticle = useCreateFaqArticle();
  const updateArticle = useUpdateFaqArticle();
  const deleteArticleMutation = useDeleteFaqArticle();

  const { rootCategories, childMap } = useMemo(() => {
    const roots: AdminCategoryResponse[] = [];
    const children = new Map<number, AdminCategoryResponse[]>();

    for (const cat of categories) {
      if (cat.parent_id === null || cat.parent_id === undefined) {
        roots.push(cat);
      } else {
        const list = children.get(cat.parent_id) || [];
        list.push(cat);
        children.set(cat.parent_id, list);
      }
    }
    roots.sort((a, b) => a.sort_order - b.sort_order);
    for (const list of children.values()) {
      list.sort((a, b) => a.sort_order - b.sort_order);
    }
    return { rootCategories: roots, childMap: children };
  }, [categories]);

  const excludedCategoryIds = useMemo(() => {
    if (!activeCategory || categoryDialogMode === 'create') {
      return new Set<number>();
    }
    const excluded = new Set<number>([activeCategory.id]);
    let added = true;
    while (added) {
      added = false;
      for (const cat of categories) {
        if (
          cat.parent_id !== null &&
          cat.parent_id !== undefined &&
          excluded.has(cat.parent_id) &&
          !excluded.has(cat.id)
        ) {
          excluded.add(cat.id);
          added = true;
        }
      }
    }
    return excluded;
  }, [activeCategory, categoryDialogMode, categories]);

  const openCreateCategory = () => {
    setCategoryDialogMode('create');
    setCategoryName('');
    setCategorySlug('');
    setCategoryDesc('');
    setCategoryParentId(null);
    setCategoryError(null);
    setCategoryModalError(null);
    setCategoryDialogOpen(true);
  };

  const openEditCategory = () => {
    if (!activeCategory) return;
    setCategoryDialogMode('edit');
    setCategoryName(activeCategory.name);
    setCategorySlug(activeCategory.slug || '');
    setCategoryDesc(activeCategory.description || '');
    setCategoryParentId(activeCategory.parent_id);
    setCategoryError(null);
    setCategoryModalError(null);
    setCategoryDialogOpen(true);
  };

  const openMoveCategory = () => {
    if (!activeCategory) return;
    setCategoryDialogMode('move');
    setCategoryName(activeCategory.name);
    setCategorySlug(activeCategory.slug || '');
    setCategoryDesc(activeCategory.description || '');
    setCategoryParentId(activeCategory.parent_id);
    setCategoryError(null);
    setCategoryModalError(null);
    setCategoryDialogOpen(true);
  };

  const handleSaveCategory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!categoryName.trim()) return;
    setCategoryModalError(null);
    try {
      if (categoryDialogMode === 'create') {
        const maxOrder = categories.length > 0 ? Math.max(...categories.map((c) => c.sort_order)) : 0;
        const newCat = await createCategory.mutateAsync({
          name: categoryName.trim(),
          description: categoryDesc.trim() || null,
          parent_id: categoryParentId || null,
          sort_order: maxOrder + 10,
          ...(categorySlug.trim() ? { slug: categorySlug.trim() } : {}),
        });
        setSelectedCategoryId(newCat.id);
      } else {
        if (!activeCategory) return;
        await updateCategory.mutateAsync({
          id: activeCategory.id,
          body: {
            name: categoryName.trim(),
            description: categoryDesc.trim() || null,
            parent_id: categoryParentId || null,
            ...(categorySlug.trim() ? { slug: categorySlug.trim() } : {}),
          },
        });
      }
      setCategoryDialogOpen(false);
    } catch (err: unknown) {
      const errorObj = err as { detail?: string; message?: string };
      setCategoryModalError(errorObj.detail || errorObj.message || 'Operation failed');
    }
  };

  const handleDeleteCategory = async () => {
    if (!activeCategory) return;
    try {
      await deleteCategory.mutateAsync(activeCategory.id);
      setConfirmDeleteCategory(false);
      setSelectedCategoryId(null);
    } catch (err: unknown) {
      const errorObj = err as { detail?: string; message?: string };
      setCategoryError(errorObj.detail || errorObj.message || 'Failed to delete category');
      setConfirmDeleteCategory(false);
    }
  };

  const handleSaveArticle = async (data: ArticleCreate | ArticleUpdate) => {
    if (selectedArticleId) {
      await updateArticle.mutateAsync({
        id: selectedArticleId,
        body: data as ArticleUpdate,
      });
    } else {
      const newArt = await createArticle.mutateAsync(data as ArticleCreate);
      setSelectedArticleId(newArt.id);
      setIsCreatingArticle(false);
    }
  };

  const handleDeleteArticle = async (id: number) => {
    await deleteArticleMutation.mutateAsync(id);
    setSelectedArticleId(null);
    setIsCreatingArticle(false);
  };

  return (
    <div>
      <PageHeader
        title="FAQ"
        description="Help center categories and articles. Changes go live as soon as you save."
      />

      {categoryError && (
        <div className="mb-4 rounded border border-[#e9b6bb] bg-[#fbe9eb] p-3 text-xs text-[#cc3340]">
          {categoryError}
        </div>
      )}

      <div className="grid grid-cols-[300px_1fr] gap-4">
        <div className="flex flex-col rounded border border-[#d8dcde] bg-white self-start">
          <div className="flex items-center justify-between border-b border-[#e9ebed] p-[14px_16px]">
            <h2 className="text-[14px] font-semibold text-[#333333] m-0">Categories</h2>
            {isLead && (
              <button
                type="button"
                className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9]"
                onClick={openCreateCategory}
              >
                New category
              </button>
            )}
          </div>

          <div className="py-2">
            {isCategoriesLoading ? (
              <div className="p-4 text-center text-xs text-[#68737d]">Loading categories...</div>
            ) : categories.length === 0 ? (
              <div className="p-4 text-center text-xs text-[#68737d]">No categories found.</div>
            ) : (
              rootCategories.map((root) => {
                const subCategories = childMap.get(root.id) || [];
                const isRootActive = activeCategoryId === root.id;

                return (
                  <React.Fragment key={root.id}>
                    <div
                      className={`flex cursor-pointer items-center justify-between px-4 py-[7px] text-sm hover:bg-[#f8f9f9] ${
                        isRootActive ? 'bg-[#e3f4fd] font-semibold text-[#144a75]' : 'text-[#333333]'
                      }`}
                      onClick={() => {
                        setSelectedCategoryId(root.id);
                        setSelectedArticleId(null);
                        setIsCreatingArticle(false);
                      }}
                    >
                      <span>{root.name}</span>
                      <span className="text-xs text-[#68737d]">{root.article_count}</span>
                    </div>

                    {subCategories.map((child) => {
                      const isChildActive = activeCategoryId === child.id;
                      return (
                        <div
                          key={child.id}
                          className={`flex cursor-pointer items-center justify-between px-4 py-[7px] pl-[34px] text-sm hover:bg-[#f8f9f9] ${
                            isChildActive ? 'bg-[#e3f4fd] font-semibold text-[#144a75]' : 'text-[#333333]'
                          }`}
                          onClick={() => {
                            setSelectedCategoryId(child.id);
                            setSelectedArticleId(null);
                            setIsCreatingArticle(false);
                          }}
                        >
                          <span>{child.name}</span>
                          <span className="text-xs text-[#68737d]">{child.article_count}</span>
                        </div>
                      );
                    })}
                  </React.Fragment>
                );
              })
            )}
          </div>

          {isLead ? (
            <div className="flex gap-1.5 border-t border-[#e9ebed] p-[10px_16px]">
              <button
                type="button"
                disabled={!activeCategory}
                className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-50"
                onClick={openEditCategory}
              >
                Edit
              </button>
              <button
                type="button"
                disabled={!activeCategory}
                className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-50"
                onClick={openMoveCategory}
              >
                Move…
              </button>
              <button
                type="button"
                disabled={
                  !activeCategory ||
                  (activeCategory.article_count > 0 || activeCategory.child_count > 0)
                }
                title={
                  activeCategory && (activeCategory.article_count > 0 || activeCategory.child_count > 0)
                    ? 'Category is not empty'
                    : undefined
                }
                className="inline-flex items-center rounded border border-[#e9b6bb] bg-white px-2.5 py-1 text-xs font-medium text-[#cc3340] hover:bg-[#fbe9eb] disabled:opacity-45 disabled:cursor-not-allowed"
                onClick={() => setConfirmDeleteCategory(true)}
              >
                Delete
              </button>
            </div>
          ) : (
            <div className="m-0 border-t border-[#e9ebed] p-[10px_16px] text-xs text-[#68737d]">
              Only team leads can change categories.
            </div>
          )}
        </div>

        <div className="flex flex-col gap-4">
          <div className="rounded border border-[#d8dcde] bg-white">
            <div className="flex items-center justify-between border-b border-[#e9ebed] p-[14px_16px]">
              <h2 className="text-[14px] font-semibold text-[#333333] m-0">
                {activeCategory ? activeCategory.name : 'All categories'} ({articles.length} articles)
              </h2>
              <button
                type="button"
                className="inline-flex items-center rounded border border-[#00b0ff] bg-[#00b0ff] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#0096d9]"
                onClick={() => {
                  setSelectedArticleId(null);
                  setIsCreatingArticle(true);
                }}
              >
                New article
              </button>
            </div>

            <table className="w-full border-collapse">
              <tbody>
                {isArticlesLoading ? (
                  <tr>
                    <td colSpan={2} className="px-4 py-6 text-center text-xs text-[#68737d]">
                      Loading articles...
                    </td>
                  </tr>
                ) : articles.length === 0 ? (
                  <tr>
                    <td colSpan={2} className="px-4 py-6 text-center text-xs text-[#68737d]">
                      No articles in this category.
                    </td>
                  </tr>
                ) : (
                  articles.map((art) => {
                    const isEditing = selectedArticleId === art.id;
                    return (
                      <tr
                        key={art.id}
                        className={`hover:bg-[#f8f9f9] cursor-pointer ${
                          isEditing ? 'bg-[#e3f4fd]' : ''
                        }`}
                        onClick={() => {
                          setSelectedArticleId(art.id);
                          setIsCreatingArticle(false);
                        }}
                      >
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-sm">
                          {isEditing ? (
                            <b className="text-[#333333]">{art.title}</b>
                          ) : (
                            <span className="text-[#1f73b7] hover:underline font-medium">
                              {art.title}
                            </span>
                          )}
                          {art.is_promoted && (
                            <span className="ml-2 inline-block rounded-[10px] bg-[#e3f4fd] px-2 py-0.5 text-[11px] font-semibold text-[#144a75] whitespace-nowrap">
                              Promoted
                            </span>
                          )}
                        </td>
                        <td className="border-b border-[#e9ebed] px-4 py-3 align-middle text-right text-xs text-[#68737d] whitespace-nowrap">
                          {isEditing ? 'Editing' : formatDate(art.updated_at)}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {(isCreatingArticle || selectedArticleId !== null) && (
            <ArticleEditor
              key={isCreatingArticle ? 'new' : (articleDetail?.id ?? selectedArticleId ?? 'edit')}
              categories={categories}
              article={isCreatingArticle ? null : articleDetail}
              defaultCategoryId={activeCategoryId}
              isLead={isLead}
              defaultAuthor={adminMe?.username}
              onSave={handleSaveArticle}
              onDelete={handleDeleteArticle}
              onCancel={() => {
                setSelectedArticleId(null);
                setIsCreatingArticle(false);
              }}
              isSaving={createArticle.isPending || updateArticle.isPending}
            />
          )}
        </div>
      </div>

      {categoryDialogOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35">
          <div className="w-[440px] max-w-[92vw] rounded-md bg-white p-[22px_24px] shadow-2xl">
            <h3 className="mb-1 text-[17px] font-semibold text-[#333333]">
              {categoryDialogMode === 'create'
                ? 'New category'
                : categoryDialogMode === 'edit'
                  ? 'Edit category'
                  : 'Move category'}
            </h3>
            <p className="mb-4 text-xs text-[#68737d]">
              {categoryDialogMode === 'move'
                ? 'Select a new parent category for this section.'
                : 'Configure help center category details.'}
            </p>

            {categoryModalError && (
              <div className="mb-3 rounded border border-[#e9b6bb] bg-[#fbe9eb] p-3 text-xs text-[#cc3340]">
                {categoryModalError}
              </div>
            )}

            <form onSubmit={handleSaveCategory} className="flex flex-col gap-3">
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#333333]">
                  Name <span className="text-[#cc3340]">*</span>
                </label>
                <input
                  type="text"
                  required
                  value={categoryName}
                  onChange={(e) => setCategoryName(e.target.value)}
                  className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
                  placeholder="e.g. Simulation settings"
                />
              </div>

              {categoryDialogMode !== 'move' && (
                <>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-[#333333]">
                      Slug <span className="text-xs font-normal text-[#68737d]">(optional)</span>
                    </label>
                    <input
                      type="text"
                      value={categorySlug}
                      onChange={(e) => setCategorySlug(e.target.value)}
                      className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
                      placeholder="e.g. simulation-settings"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-[#333333]">
                      Description <span className="text-xs font-normal text-[#68737d]">(optional)</span>
                    </label>
                    <textarea
                      rows={2}
                      value={categoryDesc}
                      onChange={(e) => setCategoryDesc(e.target.value)}
                      className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
                    />
                  </div>
                </>
              )}

              <div>
                <label className="mb-1 block text-xs font-semibold text-[#333333]">
                  Parent category
                </label>
                <select
                  value={categoryParentId ?? ''}
                  onChange={(e) =>
                    setCategoryParentId(e.target.value ? Number(e.target.value) : null)
                  }
                  className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
                >
                  <option value="">None (top-level)</option>
                  {categories
                    .filter((c) => !excludedCategoryIds.has(c.id))
                    .map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                </select>
              </div>

              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
                  onClick={() => {
                    setCategoryDialogOpen(false);
                    setCategoryModalError(null);
                  }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={createCategory.isPending || updateCategory.isPending}
                  className="inline-flex items-center rounded border border-[#00b0ff] bg-[#00b0ff] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#0096d9] disabled:opacity-50"
                >
                  Save
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {confirmDeleteCategory && activeCategory && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35">
          <div className="w-[420px] max-w-[92vw] rounded-md bg-white p-[22px_24px] shadow-2xl">
            <h3 className="mb-1 text-[17px] font-semibold text-[#333333]">Delete category?</h3>
            <p className="mb-4 text-xs text-[#68737d]">
              Are you sure you want to delete category <b>{activeCategory.name}</b>?
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
                onClick={() => setConfirmDeleteCategory(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleteCategory.isPending}
                className="inline-flex items-center rounded border border-[#e9b6bb] bg-[#cc3340] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#b02a35] disabled:opacity-50"
                onClick={handleDeleteCategory}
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
