'use client';

import { Check, Info } from 'lucide-react';
import React, { useState } from 'react';

import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { cn } from '@/lib/utils';

const LANGUAGES = [{ code: 'en', label: 'English' }] as const;

export function LanguageDialog({
  open, onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [selected, setSelected] = useState<string>(LANGUAGES[0].code);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[446px] gap-0 overflow-hidden rounded-md border-0 bg-[#f8f9fb] p-0 text-[#2d3748]">
        <div className="px-8 pb-6 pt-8">
          <DialogTitle className="border-b border-[#dfe3ea] pb-5 text-[28px] font-medium leading-none">
            Language
          </DialogTitle>
          <DialogDescription asChild>
            <div className="mt-6 flex items-start gap-3 rounded-md bg-[#d9deea] px-4 py-3 text-[13px] text-[#2d3748]">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#5b6577]" aria-hidden="true" />
              <p>Some content may not be available in your selected language and will remain in English.</p>
            </div>
          </DialogDescription>
          <div role="radiogroup" aria-label="Language" className="mt-3">
            {LANGUAGES.map((lang) => {
              const active = lang.code === selected;
              return (
                <button
                  key={lang.code}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  onClick={() => setSelected(lang.code)}
                  className={cn(
                    'flex w-full items-center justify-between border-b border-[#eceff4] px-3 py-4 text-left text-[17px]',
                    active && 'border-transparent bg-[#4fb3f6] text-white',
                  )}
                >
                  <span>{lang.label}</span>
                  {active && <Check className="h-5 w-5" aria-hidden="true" />}
                </button>
              );
            })}
          </div>
        </div>
        <div className="border-t border-[#dfe3ea] px-8 py-5">
          <button
            type="button"
            onClick={() => onOpenChange(false)}
            className="w-full rounded-md bg-[#2b8fd6] py-3 text-[17px] font-semibold text-white hover:bg-[#2582c4]"
          >
            Save
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
