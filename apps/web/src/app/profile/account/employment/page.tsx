'use client';

import React, { useState } from 'react';

import { type ProfileResponse, useSaveEmployment } from '@/lib/api/queries/profile';

import { YesNo } from '../fields';
import { ProfileGate } from '../profile-gate';
import { SectionForm } from '../section-form';

function EmploymentForm({ profile }: { profile: ProfileResponse }) {
  const save = useSaveEmployment();
  const [employed, setEmployed] = useState<boolean | null>(profile.is_employed);
  return (
    <SectionForm
      title="Employment"
      onSave={async () => {
        if (employed === null) throw new Error('Please answer the employment question');
        await save.mutateAsync({ is_employed: employed });
      }}
    >
      <YesNo
        legend="Are you presently employed, or engaged as a consultant or contractor by a firm (other than WorldQuant LLC)?"
        value={employed}
        onChange={setEmployed}
      />
    </SectionForm>
  );
}

export default function EmploymentPage() {
  return <ProfileGate>{(profile) => <EmploymentForm profile={profile} />}</ProfileGate>;
}
