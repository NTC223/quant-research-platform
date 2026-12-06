'use client';

import { Check, ChevronDown } from 'lucide-react';

import { COMMUNITY_PORTAL_CLASS } from '@/app/community/community-font';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export interface FilterOption<T extends string> {
  value: T;
  label: string;
}

export function FilterMenu<T extends string>({
  triggerLabel,
  value,
  options,
  onChange,
}: {
  triggerLabel: string;
  value: T;
  options: FilterOption<T>[];
  onChange: (value: T) => void;
}) {
  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger className="flex items-center gap-1 text-sm text-[#333333] focus:outline-none">
        {triggerLabel}
        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className={`min-w-[180px] border-0 bg-white py-2 shadow-lg ${COMMUNITY_PORTAL_CLASS}`}>
        {options.map((opt) => (
          <DropdownMenuItem
            key={opt.value}
            onSelect={() => onChange(opt.value)}
            className="flex cursor-pointer items-center justify-between gap-6 px-4 py-2 text-sm text-[#333333] focus:bg-[#f8f9f9]"
          >
            {opt.label}
            {opt.value === value && <Check className="h-4 w-4" aria-hidden="true" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
