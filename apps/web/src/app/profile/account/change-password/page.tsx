'use client';

import { useSearchParams } from 'next/navigation';
import React, { Suspense, useEffect } from 'react';

import { Button } from '@/components/ui/button';

import { buildUpdatePasswordUrl, CHANGE_PASSWORD_PATH } from './update-password-url';

type Outcome = 'success' | 'cancelled' | 'error' | null;

function readOutcome(search: string): Outcome {
  const status = new URLSearchParams(search).get('kc_action_status');
  if (status === 'success' || status === 'cancelled' || status === 'error') return status;
  return null;
}

const MESSAGES: Record<Exclude<Outcome, null>, { role: 'status' | 'alert'; text: string; className: string }> = {
  success: { role: 'status', text: 'Password changed', className: 'text-green-700' },
  cancelled: { role: 'status', text: 'Password change cancelled', className: 'text-[#555]' },
  error: { role: 'alert', text: 'Could not change password', className: 'text-red-600' },
};

function ChangePasswordContent() {
  const outcome = readOutcome(useSearchParams()?.toString() ?? '');

  useEffect(() => {
    if (outcome === null) return;
    window.history.replaceState(null, '', CHANGE_PASSWORD_PATH);
  }, [outcome]);

  const message = outcome ? MESSAGES[outcome] : null;

  return (
    <div className="space-y-4">
      <div className="border-b border-[#e5e7eb] pb-2">
        <h2 className="text-2xl text-[#333]">Change Password</h2>
      </div>
      <p className="text-sm text-[#555]">
        You will be asked to sign in again, then choose a new password on the sign-in page.
      </p>
      {message && (
        <p role={message.role} className={`text-sm ${message.className}`}>
          {message.text}
        </p>
      )}
      <Button
        type="button"
        className="bg-[#1e88e5] text-white"
        onClick={() => window.location.assign(buildUpdatePasswordUrl(window.location.origin))}
      >
        Change Password
      </Button>
    </div>
  );
}


export default function ChangePasswordPage() {
  return (
    <Suspense fallback={null}>
      <ChangePasswordContent />
    </Suspense>
  );
}
