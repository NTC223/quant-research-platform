'use client';

import React, { useState } from 'react';

import { type ProfileResponse, useSaveEducation } from '@/lib/api/queries/profile';

import { numberOrNull, orNull, SelectField, TextField, YesNo } from '../fields';
import { ProfileGate } from '../profile-gate';
import { SectionForm } from '../section-form';

const DEGREES = ["Bachelor's Degree", "Master's Degree", 'Doctorate', 'Other'].map((d) => ({ value: d, label: d }));

function EducationForm({ profile }: { profile: ProfileResponse }) {
  const save = useSaveEducation();
  const [university, setUniversity] = useState(profile.university ?? '');
  const [degree, setDegree] = useState(profile.degree ?? '');
  const [year, setYear] = useState(profile.graduation_year?.toString() ?? '');
  const [major, setMajor] = useState(profile.major ?? '');
  const [gpa, setGpa] = useState(profile.gpa?.toString() ?? '');
  const [maxGpa, setMaxGpa] = useState(profile.max_gpa?.toString() ?? '');
  const [stem, setStem] = useState<boolean | null>(profile.is_stem);
  return (
    <SectionForm
      title="Education"
      onSave={async () => {
        await save.mutateAsync({
          university: orNull(university),
          degree: orNull(degree),
          graduation_year: numberOrNull(year),
          major: orNull(major),
          gpa: numberOrNull(gpa),
          max_gpa: numberOrNull(maxGpa),
          is_stem: stem,
        });
      }}
    >
      <TextField label="University / College / Institution" required value={university} onChange={setUniversity}
        hint={'If inapplicable, type "Not applicable"'} />
      <SelectField label="Degree" value={degree} onChange={setDegree} options={DEGREES} />
      <TextField label="Graduation year" type="number" value={year} onChange={setYear} />
      <TextField label="Major" value={major} onChange={setMajor} />
      <TextField label="GPA" type="number" value={gpa} onChange={setGpa} />
      <TextField label="Max GPA" type="number" value={maxGpa} onChange={setMaxGpa} />
      <YesNo legend="Is your degree considered part of STEM?" value={stem} onChange={setStem}
        hint="Science, Technology, Engineering and Mathematics" />
    </SectionForm>
  );
}

export default function EducationPage() {
  return <ProfileGate>{(profile) => <EducationForm profile={profile} />}</ProfileGate>;
}
