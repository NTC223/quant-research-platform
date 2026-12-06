'use client';

import { useRouter } from 'next/navigation';
import React, { useRef, useState } from 'react';

import { CommunityBreadcrumb } from '@/app/community/community-breadcrumb';
import { AddFilesField } from '@/app/community/requests/add-files-field';
import { CATEGORIES, HELP_TYPES } from '@/app/community/requests/request-constants';
import { Button } from '@/components/ui/button';
import { useCreateRequest } from '@/lib/api/queries/requests';

const FIELD_LABEL = 'mb-1 block text-xs font-semibold text-[#333333]';
const FIELD_CONTROL =
  'w-full rounded-sm border border-[#d8dcde] bg-white px-3 py-2 text-sm text-[#333333] focus:outline-none focus:ring-1 focus:ring-[#00b0ff]';

export default function SubmitRequestPage() {
  const router = useRouter();
  const createRequestMutation = useCreateRequest();

  const [helpType, setHelpType] = useState('');
  const [category, setCategory] = useState('');
  const [subject, setSubject] = useState('');
  const [description, setDescription] = useState('');
  const [files, setFiles] = useState<File[]>([]);

  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const submittingRef = useRef(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    submittingRef.current = true;
    setIsSubmitting(true);
    setError(null);

    try {
      const created = await createRequestMutation.mutateAsync({
        values: {
          help_type: helpType,
          category,
          subject,
          description,
        },
        files,
      });
      router.push(`/community/requests/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'An error occurred');
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <div>
      <CommunityBreadcrumb
        segments={[
          { label: 'WorldQuant BRAIN', href: '/' },
          { label: 'Submit a request' },
        ]}
      />

      <div className="mx-auto max-w-[1160px] px-4 py-10">
        <h1 className="mb-6 text-3xl font-semibold text-[#333333]">Submit a request</h1>

        <form
          onSubmit={handleSubmit}
          className="w-full max-w-[560px] space-y-5 bg-[#efefef] p-6"
        >
          <div>
            <label htmlFor="request-help" className={FIELD_LABEL}>
              What do you need help with?<span className="text-red-600">*</span>
            </label>
            <select
              id="request-help"
              required
              value={helpType}
              onChange={(e) => setHelpType(e.target.value)}
              className={FIELD_CONTROL}
            >
              <option value="" disabled>
                -
              </option>
              {HELP_TYPES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="request-category" className={FIELD_LABEL}>
              Category<span className="text-red-600">*</span>
            </label>
            <select
              id="request-category"
              required
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className={FIELD_CONTROL}
            >
              <option value="" disabled>
                -
              </option>
              {CATEGORIES.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-[#68737d]">
              Select the most relevant category to receive support more quickly
            </p>
          </div>

          <div>
            <label htmlFor="request-subject" className={FIELD_LABEL}>
              Subject<span className="text-red-600">*</span>
            </label>
            <input
              id="request-subject"
              required
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              className={FIELD_CONTROL}
            />
            <p className="mt-1 text-xs text-[#68737d]">Summary of your question or request</p>
          </div>

          <div>
            <label htmlFor="request-description" className={FIELD_LABEL}>
              Description<span className="text-red-600">*</span>
            </label>
            <textarea
              id="request-description"
              required
              rows={6}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className={FIELD_CONTROL}
            />
            <p className="mt-1 text-xs text-[#68737d]">
              Please enter the details of your request. A member of our support staff will respond as soon as
              possible.
            </p>
          </div>

          <div>
            <span className={FIELD_LABEL}>
              Attachments <span className="font-normal text-[#68737d]">(optional)</span>
            </span>
            <AddFilesField files={files} onChange={setFiles} />
          </div>

          {error && (
            <div role="alert" className="text-sm text-red-600">
              {error}
            </div>
          )}

          <div className="flex justify-end pt-2">
            <Button
              type="submit"
              disabled={isSubmitting}
              className="min-w-[120px] bg-[#00b0ff] text-white hover:bg-[#0096d9]"
            >
              Submit
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
