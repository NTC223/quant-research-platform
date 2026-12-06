'use client';

import React, { useState } from 'react';

import { uploadImage } from '@/app/community/upload-image';
import { type ProfileResponse, useSaveBasic } from '@/lib/api/queries/profile';
import { isValidName, sanitizeName } from '@/lib/name-rules';

import { orNull, PhoneField, SelectField, TextField, YesNo } from '../fields';
import { isCompleteVnPhone, toE164Vn } from '../phone-vn';
import { ProfileGate } from '../profile-gate';
import { SectionForm } from '../section-form';

const GENDERS = [
  { value: 'female', label: 'Female' },
  { value: 'male', label: 'Male' },
  { value: 'other', label: 'Other' },
  { value: 'prefer_not', label: 'Prefer not to say' },
];

const normalizePhone = (s: string) => orNull(toE164Vn(s));

function BasicForm({ profile }: { profile: ProfileResponse }) {
  const save = useSaveBasic();
  const [firstName, setFirstName] = useState(profile.first_name ?? '');
  const [lastName, setLastName] = useState(profile.last_name ?? '');
  const [legalName, setLegalName] = useState(profile.legal_name ?? '');
  const [phone, setPhone] = useState(profile.phone ?? '');
  const [sms, setSms] = useState<boolean>(profile.sms_consent);
  const [gender, setGender] = useState<string>(profile.gender ?? '');
  const [photoUrl, setPhotoUrl] = useState<string | null>(profile.photo_url);
  const [showPhoto, setShowPhoto] = useState<boolean>(profile.show_photo);
  const [showName, setShowName] = useState<boolean>(profile.show_name);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  async function onPick(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadError(null);
    setUploading(true);
    try {
      setPhotoUrl(await uploadImage(file));
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  }

  return (
    <SectionForm
      title="Basic Details"
      busy={uploading}
      onSave={async () => {
        if (phone !== '' && !isCompleteVnPhone(phone)) {
          throw new Error('Phone number must be 10 digits starting with 0, or +84 followed by 9 digits.');
        }
        for (const [label, v] of [['First Name', firstName], ['Last Name', lastName], ['Official Full Legal Name', legalName]] as const) {
          if (v.trim() !== '' && !isValidName(v.trim())) {
            throw new Error(`${label} may contain only letters and spaces.`);
          }
        }
        await save.mutateAsync({
          first_name: orNull(firstName),
          last_name: orNull(lastName),
          legal_name: orNull(legalName),
          phone: normalizePhone(phone),
          sms_consent: sms,
          gender: (orNull(gender) as ProfileResponse['gender']) ?? null,
          photo_url: photoUrl,
          show_photo: showPhoto,
          show_name: showName,
        });
      }}
    >
      <div>
        <div className="mb-1 text-sm font-semibold text-[#333]">Profile photo</div>
        {photoUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={photoUrl} alt="Profile" className="mb-2 h-20 w-20 rounded-full object-cover" />
        ) : (
          <p className="mb-2 text-sm text-[#555]">No photo uploaded</p>
        )}
        <input type="file" accept=".jpg,.jpeg,.png" onChange={onPick} aria-label="Profile photo file" className="text-sm" />
        <p className="mt-1 text-[11px] text-[#777]">Accepted formats: .jpg, .jpeg, .png. Max file size: 5MB</p>
        {uploadError && <p role="alert" className="text-sm text-red-600">{uploadError}</p>}
      </div>
      <YesNo legend="Do you agree to show your photo in public pages?*" value={showPhoto} onChange={setShowPhoto}
        hint="Changes will be publically visible after moderation" />
      <TextField label="First Name" required value={firstName} onChange={(v) => setFirstName(sanitizeName(v))} />
      <TextField label="Last Name" required value={lastName} onChange={(v) => setLastName(sanitizeName(v))} />
      <TextField label="Official Full Legal Name" required value={legalName} onChange={(v) => setLegalName(sanitizeName(v))}
        hint="Full legal name as stated in your national ID or passport." />
      <YesNo legend="Do you agree to show your name in public pages?*" value={showName} onChange={setShowName}
        hint="Changes will be publically visible after moderation" />
      <PhoneField label="Phone Number" required value={phone} onChange={setPhone}
        hint="Vietnamese number: 0 + 9 digits (10 digits), or +84 + 9 digits." />
      <YesNo legend="Do you agree to be contacted via text/SMS?*" value={sms} onChange={setSms}
        hint="Additional fees may apply. You can opt out of receiving these SMS messages at any time by updating this setting in your account page." />
      <SelectField label="Gender" required value={gender} onChange={setGender} options={GENDERS} />
    </SectionForm>
  );
}

export default function BasicDetailsPage() {
  return <ProfileGate>{(profile) => <BasicForm profile={profile} />}</ProfileGate>;
}
