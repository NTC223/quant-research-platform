'use client';

import { Suspense, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';

import { CommunityBreadcrumb } from '@/app/community/community-breadcrumb';
import { RichTextEditor } from '@/app/community/rich-text-editor';
import { ErrorState } from '@/components/data/error-state';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { useCreatePost, useTopics } from '@/lib/api/queries/community';

export default function NewPostPage() {
  return (
    <Suspense fallback={<Skeleton className="m-8 h-64 w-full max-w-3xl" />}>
      <NewPostPageInner />
    </Suspense>
  );
}

function NewPostPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [uploading, setUploading] = useState(false);
  const [topicSlug, setTopicSlug] = useState(searchParams.get('topic') ?? '');

  const topicsQuery = useTopics();
  const selectedTopic = topicsQuery.data?.items.find((t) => t.slug === topicSlug);
  const createPost = useCreatePost(selectedTopic ? `${selectedTopic.id}-${selectedTopic.slug}` : '');

  if (topicsQuery.isLoading) return <Skeleton className="m-8 h-64 w-full max-w-3xl" />;
  if (topicsQuery.error) {
    return <ErrorState error={topicsQuery.error} onRetry={() => topicsQuery.refetch()} />;
  }
  if (!topicsQuery.data) return null;

  const topics = topicsQuery.data.items;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    createPost.mutate(
      { title, body },
      {
        onSuccess: (post) => {
          router.push(`/community/posts/${post.id}-${post.slug}`);
        },
      },
    );
  };

  return (
    <div>
      <CommunityBreadcrumb
        segments={[
          { label: 'WorldQuant BRAIN', href: '/' },
          { label: 'Community', href: '/community' },
          { label: 'New post' },
        ]}
      />

      <div className="mx-auto max-w-3xl px-4 py-8">
        <h1 className="mb-6 text-2xl font-semibold text-[#333333]">What is your post about?</h1>

        <form onSubmit={handleSubmit} className="space-y-4 rounded-lg bg-[#f8f9f9] p-6">
          <div>
            <label htmlFor="new-post-title" className="mb-1 block text-sm font-medium text-[#333333]">
              Title
            </label>
            <input
              id="new-post-title"
              className="w-full rounded-md border border-[#d8dcde] bg-white px-3 py-2 text-sm text-[#333333]"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
          </div>

          <div>
            <span className="mb-1 block text-sm font-medium text-[#333333]">Details (optional)</span>
            <RichTextEditor
              value={body}
              onChange={setBody}
              onUploadingChange={setUploading}
              placeholder="Share the details..."
              minHeight="200px"
            />
          </div>

          <div>
            <label htmlFor="new-post-topic" className="mb-1 block text-sm font-medium text-[#333333]">
              Topic
            </label>
            <select
              id="new-post-topic"
              className="w-full rounded-md border border-[#d8dcde] bg-white px-3 py-2 text-sm text-[#333333]"
              value={topicSlug}
              onChange={(e) => setTopicSlug(e.target.value)}
              required
            >
              <option value="" disabled>
                Select a topic
              </option>
              {topics.map((topic) => (
                <option key={topic.id} value={topic.slug}>
                  {topic.name}
                </option>
              ))}
            </select>
          </div>

          <Button
            type="submit"
            className="bg-[#1f73b7] text-white hover:bg-[#144a75]"
            disabled={createPost.isPending || !topicSlug || uploading}
          >
            Submit
          </Button>
        </form>
      </div>
    </div>
  );
}
