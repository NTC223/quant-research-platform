'use client';

import React, { useState } from 'react';

import { type ProfileResponse, useSaveLocation } from '@/lib/api/queries/profile';

import { orNull, TextField } from '../fields';
import { ProfileGate } from '../profile-gate';
import { SectionForm } from '../section-form';

function LocationForm({ profile }: { profile: ProfileResponse }) {
  const save = useSaveLocation();
  const [country, setCountry] = useState(profile.country ?? '');
  const [city, setCity] = useState(profile.city ?? '');
  return (
    <SectionForm
      title="Location"
      onSave={async () => {
        await save.mutateAsync({ country: orNull(country), city: orNull(city) });
      }}
    >
      <TextField label="Country / Region of Residence" required value={country} onChange={setCountry}
        hint="The Country / Region you currently live in." />
      <TextField label="City" value={city} onChange={setCity} />
    </SectionForm>
  );
}

export default function LocationPage() {
  return <ProfileGate>{(profile) => <LocationForm profile={profile} />}</ProfileGate>;
}
