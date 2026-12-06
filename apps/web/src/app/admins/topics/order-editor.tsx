'use client';

import { DragDropContext, Draggable, Droppable, type DropResult } from '@hello-pangea/dnd';
import React, { useState } from 'react';

import { useUpdateTopic } from '@/lib/api/queries/admins';
import type { components } from '@/lib/api/schema';

type Topic = components['schemas']['AdminTopicResponse'];

export function TopicOrderEditor({
  topics,
  onClose,
}: {
  topics: Topic[];
  onClose: () => void;
}) {
  const [items, setItems] = useState<Topic[]>(topics);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const updateTopic = useUpdateTopic();

  const changed = items.filter((t, i) => topics[i]?.id !== t.id).length > 0;

  const onDragEnd = (result: DropResult) => {
    if (!result.destination || result.destination.index === result.source.index) return;
    const next = [...items];
    const [moved] = next.splice(result.source.index, 1);
    next.splice(result.destination.index, 0, moved);
    setItems(next);
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const updates = items
        .map((t, i) => ({ topic: t, order: (i + 1) * 10 }))
        .filter(({ topic, order }) => topic.sort_order !== order);
      await Promise.all(
        updates.map(({ topic, order }) =>
          updateTopic.mutateAsync({ id: topic.id, body: { sort_order: order } }),
        ),
      );
      onClose();
    } catch (err) {
      const e = err as { detail?: string; message?: string };
      setError(e.detail || e.message || 'Could not save the order. Nothing was lost, try again.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded border border-[#d8dcde] bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e9ebed] bg-[#fffbf0] px-4 py-3">
        <span className="text-[13px] text-[#333333]">
          Drag the topics into the order you want, then save.{' '}
          {changed ? (
            <b className="text-[#7a5200]">Unsaved changes.</b>
          ) : (
            <span className="text-[#68737d]">No changes yet.</span>
          )}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={!changed || saving}
            onClick={() => setItems(topics)}
            className="rounded border border-[#d8dcde] bg-white px-3 py-1.5 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45"
          >
            Reset
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={onClose}
            className="rounded border border-[#d8dcde] bg-white px-3 py-1.5 text-xs font-medium text-[#333333] hover:bg-[#f8f9f9] disabled:opacity-45"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!changed || saving}
            onClick={save}
            className="rounded border border-[#00b0ff] bg-[#00b0ff] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#0096d9] disabled:opacity-45"
          >
            {saving ? 'Saving…' : 'Save order'}
          </button>
        </div>
      </div>

      {error && (
        <div className="border-b border-[#e9b6bb] bg-[#fbe9eb] px-4 py-2 text-xs text-[#cc3340]">{error}</div>
      )}

      <DragDropContext onDragEnd={onDragEnd}>
        <Droppable droppableId="topics">
          {(drop) => (
            <ul ref={drop.innerRef} {...drop.droppableProps}>
              {items.map((topic, index) => {
                const moved = topics[index]?.id !== topic.id;
                return (
                  <Draggable key={topic.id} draggableId={String(topic.id)} index={index}>
                    {(drag, snap) => (
                      <li
                        ref={drag.innerRef}
                        {...drag.draggableProps}
                        className={`flex items-center gap-4 border-b border-[#e9ebed] bg-white px-4 py-3 ${
                          snap.isDragging ? 'shadow-lg ring-1 ring-[#00b0ff]' : ''
                        }`}
                        style={drag.draggableProps.style}
                      >
                        <span
                          {...drag.dragHandleProps}
                          aria-label={`Drag ${topic.name}`}
                          className="cursor-grab select-none px-1 text-lg leading-none text-[#68737d]"
                        >
                          ⠿
                        </span>
                        <span
                          className={`w-7 text-center text-sm font-semibold ${
                            moved ? 'text-[#7a5200]' : 'text-[#68737d]'
                          }`}
                        >
                          {index + 1}
                        </span>
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-semibold text-[#333333]">
                            {topic.name}
                            {topic.hidden_at ? (
                              <span className="ml-2 rounded-[10px] bg-[#e9ebed] px-2 py-0.5 align-middle text-[11px] font-semibold text-[#68737d]">
                                Hidden
                              </span>
                            ) : null}
                          </div>
                          <div className="truncate text-xs text-[#68737d]">{topic.description || '—'}</div>
                        </div>
                        <span className="text-xs text-[#68737d]">{topic.post_count} posts</span>
                      </li>
                    )}
                  </Draggable>
                );
              })}
              {drop.placeholder}
            </ul>
          )}
        </Droppable>
      </DragDropContext>
    </div>
  );
}
