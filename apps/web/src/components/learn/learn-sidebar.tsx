'use client';

import Link from 'next/link';

interface NavItem {
  label: string;
  href: string;
  btnClass: string;
  linkClass: string;
  external?: boolean;
}

const navItems: NavItem[] = [
  {
    label: 'Operators',
    href: '/learn/operators',
    btnClass: 'learn__submenu-btn--references',
    linkClass: 'learn__submenu-link--references',
  },
  {
    label: 'FAQ',
    href: '/community/faq',
    btnClass: 'learn__submenu-btn--faq',
    linkClass: 'learn__submenu-link--faq',
  },
];

interface LearnSidebarProps {
  activePath?: string;
}

export function LearnSidebar({ activePath }: LearnSidebarProps) {
  return (
    <div className="learn__sidebar learn__sidebar--learn">
      <div className="learn__sidebar__container">
        {navItems.map((item) => {
          const isActive = !item.external && item.href === activePath;
          return item.external ? (
            <a
              key={item.label}
              className={`learn__submenu ${item.btnClass}`}
              href={item.href}
              target="_blank"
              rel="noreferrer"
            >
              <span className={`learn__submenu-link ${item.linkClass}`}>
                <span>{item.label}</span>
              </span>
            </a>
          ) : (
            <Link
              key={item.label}
              className={`learn__submenu ${item.btnClass}${isActive ? ' active' : ''}`}
              href={item.href}
              aria-current={isActive ? 'page' : undefined}
            >
              <span className={`learn__submenu-link ${item.linkClass}`}>
                <span>{item.label}</span>
              </span>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
