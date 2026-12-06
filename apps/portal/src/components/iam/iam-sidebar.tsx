'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';

import { SIDEBAR_ITEM, SIDEBAR_ITEM_ACTIVE, SIDEBAR_ITEM_IDLE } from '@/components/app-shell';
import { cn } from '@/lib/utils';

export const IAM_NAV = [
  {
    group: 'Identity',
    items: [
      ['/iam/users', 'Users'],
      ['/iam/groups', 'Groups'],
    ],
  },
  {
    group: 'Access',
    items: [
      ['/iam/policies', 'Policies'],
      ['/iam/simulator', 'Simulator'],
    ],
  },
  {
    group: 'Audit',
    items: [
      ['/iam/audit', 'Audit Log'],
    ],
  },
] as const;

export function IamSidebar() {
  const pathname = usePathname();

  return (
    <div className="flex flex-col gap-3">
      {IAM_NAV.map((group) => (
        <div key={group.group} className="flex flex-col">
          <p className="px-5 pb-1 text-[11px] font-medium text-[#8b949b]">{group.group}</p>
          {group.items.map(([href, label]) => {
            const isActive =
              pathname === href || (pathname ? pathname.startsWith(href + '/') : false);
            return (
              <Link
                key={href}
                href={href}
                aria-current={isActive ? 'page' : undefined}
                className={cn(SIDEBAR_ITEM, 'pl-8', isActive ? SIDEBAR_ITEM_ACTIVE : SIDEBAR_ITEM_IDLE)}
              >
                {label}
              </Link>
            );
          })}
        </div>
      ))}
    </div>
  );
}
