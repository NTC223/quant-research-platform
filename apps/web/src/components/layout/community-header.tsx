'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Montserrat } from 'next/font/google';
import { ChevronDown } from 'lucide-react';

import { COMMUNITY_PORTAL_CLASS } from '@/app/community/community-font';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useAdminMe } from '@/lib/api/queries/admins';
import { useCurrentUser } from '@/lib/use-current-user';

const montserrat = Montserrat({ subsets: ['latin'], weight: ['400', '500', '600', '700'] });

const SUBMIT_REQUEST_URL = '/community/submit-request';
const BRAIN_LOGO_URL = '/static/media/minhanh-brain-dark.2fe3cf9f4b8516f5.svg';

export function CommunityHeader() {
  const { user } = useCurrentUser();
  const { data: adminMe } = useAdminMe();
  const inAdmin = usePathname()?.startsWith('/admins') ?? false;
  const newTab = inAdmin ? { target: '_blank', rel: 'noopener noreferrer' } : {};

  return (
    <header
      className={`${montserrat.className} shrink-0 bg-black`}
      data-testid="community-header"
    >
      <div className="mx-auto flex h-[66px] w-full max-w-[1160px] items-center justify-between gap-6 px-4">
        <Link href="/community" aria-label="WorldQuant BRAIN Community" {...newTab} className="shrink-0">
          <span
            aria-hidden="true"
            className="block h-[43px] w-[130px] bg-contain bg-left bg-no-repeat"
            style={{ backgroundImage: `url(${BRAIN_LOGO_URL})` }}
          />
        </Link>
        <nav className="flex items-center gap-6 text-sm">
          <Link href="/simulate" {...newTab} className="text-[#c2c8cc] hover:text-white">
            BRAIN platform
          </Link>
          <Link href="/community" aria-current="page" {...newTab} className="font-semibold text-white">
            Community
          </Link>
          {!inAdmin && (
            <>
              <Link href="/community/faq" className="text-[#c2c8cc] hover:text-white">
                FAQ
              </Link>
              <a href={SUBMIT_REQUEST_URL} className="text-[#c2c8cc] hover:text-white">
                Submit a request
              </a>
            </>
          )}
        </nav>
        <div className="flex shrink-0 items-center gap-4 text-sm">
          {user && (
            <DropdownMenu modal={false}>
              <DropdownMenuTrigger className="flex items-center gap-1 text-[#c2c8cc] [font:inherit] hover:text-white focus:outline-none">
                <span>{user.username}</span>
                <ChevronDown className="h-3 w-3" aria-hidden="true" />
              </DropdownMenuTrigger>
              <DropdownMenuContent
                align="end"
                className={`min-w-[200px] border-0 bg-white py-2 shadow-lg ${COMMUNITY_PORTAL_CLASS}`}
              >
                <DropdownMenuItem
                  asChild
                  className="cursor-pointer px-4 py-2 text-sm text-[#333333] focus:bg-[#f8f9f9]"
                >
                  <Link href={`/community/users/${user.username}`}>My profile</Link>
                </DropdownMenuItem>
                <DropdownMenuItem
                  asChild
                  className="cursor-pointer px-4 py-2 text-sm text-[#333333] focus:bg-[#f8f9f9]"
                >
                  <Link href="/community/requests">My activities</Link>
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          {adminMe &&
            (inAdmin ? (
              <span className="rounded-full bg-white/15 px-2.5 py-0.5 text-xs font-semibold text-white">
                {adminMe.role === 'lead' ? 'Team lead' : 'Moderator'}
              </span>
            ) : (
              <Link href="/admins" className="text-white hover:underline">
                Admin
              </Link>
            ))}
          <a href="/oauth2/sign_out" className="text-[#c2c8cc] hover:text-white">
            Sign out
          </a>
        </div>
      </div>
    </header>
  );
}
