'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import React, { useState } from 'react';

import {
  useAdminMe,
  useAdminTopics,
  useCreateTopic,
  useDeleteTopic,
  useHideTopic,
  useUnhideTopic,
  useUpdateTopic,
} from '@/lib/api/queries/admins';
import type { components } from '@/lib/api/schema';
import { AdminGuard } from '../admin-guard';
import { TopicOrderEditor } from './order-editor';
import { PageHeader } from '../page-header';

type AdminTopicResponse = components['schemas']['AdminTopicResponse'];

export default function AdminTopicsPage() {
  const { data: topicsData, isLoading } = useAdminTopics();
  const isLead = useAdminMe().data?.role === 'lead';
  const router = useRouter();
  const createTopic = useCreateTopic();
  const updateTopic = useUpdateTopic();
  const deleteTopic = useDeleteTopic();
  const hideTopic = useHideTopic();
  const unhideTopic = useUnhideTopic();

  const [reordering, setReordering] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingTopic, setEditingTopic] = useState<AdminTopicResponse | null>(null);
  const [formName, setFormName] = useState('');
  const [formDescription, setFormDescription] = useState('');
  const [saveError, setSaveError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [confirmDeleteTopic, setConfirmDeleteTopic] = useState<AdminTopicResponse | null>(null);

  const topics = [...(topicsData?.items || [])].sort((a, b) => a.sort_order - b.sort_order);

  const openCreateDialog = () => {
    setEditingTopic(null);
    setFormName('');
    setFormDescription('');
    setSaveError(null);
    setDialogOpen(true);
  };

  const openEditDialog = (topic: AdminTopicResponse) => {
    setEditingTopic(topic);
    setFormName(topic.name);
    setFormDescription(topic.description || '');
    setSaveError(null);
    setDialogOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formName.trim()) return;
    setSaveError(null);

    try {
      if (editingTopic) {
        await updateTopic.mutateAsync({
          id: editingTopic.id,
          body: {
            name: formName.trim(),
            description: formDescription.trim() || null,
          },
        });
      } else {
        const maxOrder = topics.length > 0 ? Math.max(...topics.map((t) => t.sort_order)) : 0;
        await createTopic.mutateAsync({
          name: formName.trim(),
          description: formDescription.trim() || null,
          sort_order: maxOrder + 10,
        });
      }
      setDialogOpen(false);
    } catch (err: unknown) {
      const errorObj = err as { detail?: string; message?: string };
      setSaveError(errorObj.detail || errorObj.message || 'Operation failed');
    }
  };

  const handleDelete = async (topic: AdminTopicResponse) => {
    setDeleteError(null);
    setConfirmDeleteTopic(topic);
  };

  const confirmDelete = async () => {
    if (!confirmDeleteTopic) return;
    try {
      await deleteTopic.mutateAsync(confirmDeleteTopic.id);
      setConfirmDeleteTopic(null);
    } catch (err: unknown) {
      const errorObj = err as { detail?: string; message?: string };
      setDeleteError(errorObj.detail || errorObj.message || 'Failed to delete topic');
    }
  };

  return (
    <AdminGuard minRole="moderator">
      <div>
        <PageHeader
          title="Topics"
          description="The top-level sections of the forum. Click a topic to see its posts and pin up to 3."
          actions={
            isLead && !reordering ? (
              <>
              <button
                type="button"
                className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-[7px] text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
                onClick={() => setReordering(true)}
              >
                Edit order
              </button>
              <button
            type="button"
            className="inline-flex items-center gap-1.5 rounded border border-[#00b0ff] bg-[#00b0ff] px-3.5 py-[7px] text-[13px] font-medium text-white hover:bg-[#0096d9]"
            onClick={openCreateDialog}
          >
            New topic
          </button>
              </>
            ) : undefined
          }
        />

        {deleteError && (
          <div className="mb-4 rounded border border-[#e9b6bb] bg-[#fbe9eb] p-3 text-xs text-[#cc3340]">
            {deleteError}
          </div>
        )}

        {reordering ? (
          <TopicOrderEditor topics={topics} onClose={() => setReordering(false)} />
        ) : (
        <div className="overflow-hidden rounded border border-[#d8dcde] bg-white">
          <table className="w-full table-fixed border-collapse">
            <colgroup>
              <col style={{ width: '56px' }} />
              <col style={{ width: '220px' }} />
              <col style={{ width: '100px' }} />
              <col />
              <col style={{ width: '64px' }} />
              <col style={{ width: '250px' }} />
            </colgroup>
            <thead>
              <tr>
                <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  #
                </th>
                <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Name
                </th>
                <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Status
                </th>
                <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Description
                </th>
                <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]">
                  Posts
                </th>
                <th className="bg-white border-b border-[#d8dcde] px-4 py-2.5 text-left text-xs font-semibold text-[#68737d]" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#68737d]">
                    Loading topics...
                  </td>
                </tr>
              ) : topics.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#68737d]">
                    No topics found.
                  </td>
                </tr>
              ) : (
                topics.map((topic, index) => (
                  <tr
                    key={topic.id}
                    className={`cursor-pointer hover:bg-[#f8f9f9] ${topic.hidden_at ? 'opacity-60' : ''}`}
                    onClick={() => router.push(`/admins/topics/${topic.id}`)}
                  >
                    <td className="border-b border-[#e9ebed] px-4 py-3 align-middle text-sm text-[#68737d]">{index + 1}</td>
                    <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-sm font-semibold text-[#333333]">
                      <Link href={`/admins/topics/${topic.id}`} className="text-[#1f73b7] hover:underline">
                        {topic.name}
                      </Link>
                    </td>
                    <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs">
                      {topic.hidden_at ? (
                        <span className="rounded-[10px] bg-[#e9ebed] px-2 py-0.5 text-[11px] font-semibold text-[#68737d]">
                          Hidden
                        </span>
                      ) : (
                        <span className="rounded-[10px] bg-[#e3f4fd] px-2 py-0.5 text-[11px] font-semibold text-[#144a75]">
                          Visible
                        </span>
                      )}
                    </td>
                    <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-xs text-[#68737d]">
                      {topic.description || '—'}
                    </td>
                    <td className="border-b border-[#e9ebed] px-4 py-3 align-top text-sm text-[#333333]">
                      {topic.post_count}
                    </td>
                    <td
                      className="border-b border-[#e9ebed] px-4 py-3 align-middle text-right whitespace-nowrap"
                      style={{ display: 'table-cell' }}
                      onClick={(e) => e.stopPropagation()}
                    >
                      {isLead && <><button
                        type="button"
                        className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45"
                        disabled={hideTopic.isPending || unhideTopic.isPending}
                        onClick={() => (topic.hidden_at ? unhideTopic : hideTopic).mutate(topic.id)}
                        title={topic.hidden_at ? 'Show this topic to members again' : 'Hide from members. Nothing is deleted.'}
                      >
                        {topic.hidden_at ? 'Show' : 'Hide'}
                      </button>
                      <button
                        type="button"
                        className="ml-1.5 inline-flex items-center gap-1 rounded border border-[#d8dcde] bg-white px-2.5 py-1 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9]"
                        onClick={() => openEditDialog(topic)}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="ml-1.5 inline-flex items-center gap-1 rounded border border-[#e9b6bb] bg-white px-2.5 py-1 text-xs font-medium text-[#cc3340] hover:bg-[#fbe9eb]"
                        onClick={() => handleDelete(topic)}
                      >
                        Delete
                      </button></>}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
          <div className="flex justify-between items-center p-[12px_16px] text-xs text-[#68737d]">
            <span>Deleting a topic permanently removes its posts and comments. Use Hide to keep them.</span>
          </div>
        </div>
        )}

        {dialogOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35">
            <div className="w-[460px] max-w-[92vw] rounded-md bg-white p-[22px_24px] shadow-2xl">
              <h3 className="mb-1 text-[17px] font-semibold text-[#333333]">
                {editingTopic ? 'Edit topic' : 'New topic'}
              </h3>
              <p className="mb-4 text-xs text-[#68737d]">
                Configure forum topic details. Topics are visible to all users.
              </p>
              {saveError && (
                <div className="mb-3 rounded border border-[#e9b6bb] bg-[#fbe9eb] p-3 text-xs text-[#cc3340]">
                  {saveError}
                </div>
              )}
              <form onSubmit={handleSave} className="flex flex-col gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-[#333333]">
                    Name <span className="text-[#cc3340]">*</span>
                  </label>
                  <input
                    type="text"
                    required
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
                    placeholder="e.g. General Discussion"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-[#333333]">
                    Description <span className="text-xs font-normal text-[#68737d]">(optional)</span>
                  </label>
                  <textarea
                    rows={3}
                    value={formDescription}
                    onChange={(e) => setFormDescription(e.target.value)}
                    className="w-full rounded border border-[#d8dcde] bg-white px-2.5 py-1.5 text-sm text-[#333333] focus:border-[#00b0ff] focus:outline-none"
                    placeholder="Brief description of this topic"
                  />
                </div>
                <div className="mt-4 flex justify-end gap-2">
                  <button
                    type="button"
                    className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
                    onClick={() => {
                      setDialogOpen(false);
                      setSaveError(null);
                    }}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={createTopic.isPending || updateTopic.isPending}
                    className="inline-flex items-center rounded border border-[#00b0ff] bg-[#00b0ff] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#0096d9] disabled:opacity-50"
                  >
                    Save
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {confirmDeleteTopic && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35">
            <div className="w-[420px] max-w-[92vw] rounded-md bg-white p-[22px_24px] shadow-2xl">
              <h3 className="mb-1 text-[17px] font-semibold text-[#333333]">Delete topic permanently?</h3>
              <p className="mb-4 text-xs text-[#68737d]">
                Are you sure you want to delete <b>{confirmDeleteTopic.name}</b>?{' '}
                {confirmDeleteTopic.post_count > 0
                  ? `This permanently deletes the topic, its ${confirmDeleteTopic.post_count} ${
                      confirmDeleteTopic.post_count === 1 ? 'post' : 'posts'
                    } (and all their comments and votes), including posts already removed by moderators. This cannot be undone.`
                  : 'This permanently deletes the topic. This topic has no posts. This cannot be undone.'}
              </p>
              {deleteError && (
                <div className="mb-3 rounded border border-[#e9b6bb] bg-[#fbe9eb] p-3 text-xs text-[#cc3340]">
                  {deleteError}
                </div>
              )}
              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  className="inline-flex items-center rounded border border-[#d8dcde] bg-white px-3.5 py-1.5 text-[13px] font-medium text-[#333333] hover:bg-[#f8f9f9]"
                  onClick={() => {
                    setConfirmDeleteTopic(null);
                    setDeleteError(null);
                  }}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={deleteTopic.isPending}
                  className="inline-flex items-center rounded border border-[#e9b6bb] bg-[#cc3340] px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-[#b02a35] disabled:opacity-50"
                  onClick={confirmDelete}
                >
                  Delete permanently
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </AdminGuard>
  );
}
