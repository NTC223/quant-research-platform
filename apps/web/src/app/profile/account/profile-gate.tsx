'use client';

import React from 'react';

import { type ProfileResponse, useProfile } from '@/lib/api/queries/profile';

export function ProfileGate({ children }: { children: (profile: ProfileResponse) => React.ReactNode }) {
  const { data, error, isLoading } = useProfile();
  if (isLoading) return <p className="text-sm text-[#777]">Loading…</p>;
  if (error || !data) {
    return (
      <p role="alert" className="text-sm text-red-600">
        {error instanceof Error ? error.message : 'Could not load your profile'}
      </p>
    );
  }
  return <>{children(data)}</>;
}
