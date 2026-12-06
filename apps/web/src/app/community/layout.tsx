import { communityFont } from './community-font';

import { CommunityFooter } from '@/components/layout/community-footer';

export default function CommunityLayout({ children }: { children: React.ReactNode }) {
  return (
    <div
      className={`${communityFont.className} flex min-h-full flex-col [&_button]:[font-family:inherit] [&_h1]:[font-family:inherit] [&_h2]:[font-family:inherit] [&_h3]:[font-family:inherit]`}
      style={{ backgroundColor: '#ffffff', color: '#333333' }}
    >
      <div className="flex-1">{children}</div>
      <CommunityFooter />
    </div>
  );
}
