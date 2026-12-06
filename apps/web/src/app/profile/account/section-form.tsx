'use client';

import React, { useState } from 'react';

import { Button } from '@/components/ui/button';

export function SectionForm({
  title,
  onSave,
  busy = false,
  children,
}: {
  title: string;
  onSave: () => Promise<void>;
  busy?: boolean;
  children: React.ReactNode;
}) {
  const [certified, setCertified] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      await onSave();
      setSaved(true);
      setCertified(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save');
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      <div className="border-b border-[#e5e7eb] pb-2">
        <h2 className="text-2xl text-[#333]">{title}</h2>
      </div>
      <p className="text-[11px] text-[#777]">Please review that all required information is correct.</p>
      {children}
      <label className="flex items-start gap-2 text-[11px] text-[#777]">
        <input
          type="checkbox"
          checked={certified}
          onChange={(e) => setCertified(e.target.checked)}
          className="mt-0.5"
        />
        <span>
          I hereby certify that all of the information provided is true, correct and complete to the best of
          my knowledge. If any of this information changes, I will promptly update my profile using these forms.
        </span>
      </label>
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
      {saved && (
        <p role="status" className="text-sm text-green-700">
          Saved
        </p>
      )}
      <div className="text-center">
        <Button type="submit" disabled={!certified || saving || busy} className="bg-[#1e88e5] px-10 text-white">
          Save
        </Button>
      </div>
    </form>
  );
}
