'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useState, useRef, useEffect } from 'react';
import { cn } from '@/lib/utils';
import { useChallengeMe } from '@/lib/api/queries/challenge';
import { shortDisplayName } from '@/lib/display-name';
import { useCurrentUser } from '@/lib/use-current-user';
import { LanguageDialog } from './language-dialog';

export function Navbar() {
  const pathname = usePathname();
  const { user } = useCurrentUser();
  const challengeMe = useChallengeMe();
  const scoreLabel =
    challengeMe.data !== undefined ? (
      <span data-testid="nav-challenge-score">Score: {challengeMe.data.total.toLocaleString()}</span>
    ) : null;
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [challengeOpen, setChallengeOpen] = useState(false);
  const [languageOpen, setLanguageOpen] = useState(false);
  const [messagesOpen, setMessagesOpen] = useState(false);

  const headerRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!document.getElementById('root')) {
      const parent = headerRef.current?.parentElement;
      if (parent && !parent.id) {
        parent.id = 'root';
      }
    }

    const handleClickOutside = (event: MouseEvent) => {
      if (headerRef.current && !headerRef.current.contains(event.target as Node)) {
        setUserMenuOpen(false);
        setChallengeOpen(false);
        setMessagesOpen(false);
      }
    };

    document.addEventListener('click', handleClickOutside);
    return () => {
      document.removeEventListener('click', handleClickOutside);
    };
  }, []);

  const isSimulateActive = pathname === '/simulate';
  const isAlphasActive = pathname === '/alphas' || pathname.startsWith('/alphas');
  const isChallengeActive = pathname === '/challenge' || pathname.startsWith('/challenge');
  const isLearnActive = pathname === '/learn' || pathname.startsWith('/learn');
  const isDataActive = pathname === '/data' || pathname.startsWith('/data');

  return (
    <>
    <header
      ref={headerRef}
      className="header header--user"
      id="header"
    >
      <h1 className="header__logo">
        <Link className="header__logo-link" href="/simulate" />
      </h1>
      <nav className="header__nav">
        <Link
          className={cn('header__nav-link simulate', isSimulateActive && 'active')}
          href="/simulate"
          aria-current={isSimulateActive ? 'page' : undefined}
          data-testid="nav-simulate"
        >
          <div className="header__img header__img--simulate">Simulate</div>
        </Link>
        <Link
          className={cn('header__nav-link', isAlphasActive && 'active')}
          href="/alphas"
          aria-current={isAlphasActive ? 'page' : undefined}
          data-testid="nav-alphas"
        >
          <div className="header__img header__img--alpha">Alphas</div>
        </Link>
        <div className="header__nav-link header__nav-competitions" data-testid="nav-challenge-desktop">
          <div
            role="listbox"
            aria-expanded={challengeOpen}
            className={cn(
              'ui dropdown competitions__dropdown header__nav-link header__img header__img--competitions',
              isChallengeActive && 'active',
              challengeOpen && 'active visible'
            )}
            tabIndex={0}
            onClick={() => setChallengeOpen(!challengeOpen)}
          >
            <div className="divider text !min-w-0">Challenge</div>
            <div className={cn('menu transition competitions__dropdown-menu', challengeOpen && 'visible')}>
              <div role="option" className="item competitions__dropdown competitions__dropdown--smooth">
                <Link
                  className="competitions__dropdown-link"
                  href="/challenge"
                  aria-current={isChallengeActive ? 'page' : undefined}
                >
                  <div className="competitions__dropdown-notification competitions__dropdown-notification--green"></div>
                  <div className="competitions__dropdown-name">Challenge</div>
                  <div className="competitions__dropdown-right-column competitions__dropdown-right-column--green">
                    {scoreLabel}
                  </div>
                </Link>
              </div>
            </div>
          </div>
        </div>
        <Link
          className={cn('header__nav-link', isLearnActive && 'active')}
          href="/learn"
          aria-current={isLearnActive ? 'page' : undefined}
          data-testid="nav-learn"
        >
          <div className="intro-dashboard-step-3 header__img intro-dashboard-step-3 header__img--learn">
            Learn
          </div>
        </Link>
        <Link
          className={cn('header__nav-link', isDataActive && 'active')}
          href="/data"
          aria-current={isDataActive ? 'page' : undefined}
          data-testid="nav-data"
        >
          <div className="intro-dashboard-step-3 header__img intro-dashboard-step-3 header__img--data">
            Data
          </div>
        </Link>
        <Link
          href="/community"
          aria-label="Community"
          className="header__nav-link"
        >
          <div className="header__img header__img--community">Community</div>
        </Link>
      </nav>
      <nav className="header__nav-auth">
        <div className="header__nav-auth-list">
          <div
            role="listbox"
            aria-expanded={messagesOpen}
            className={cn(
              'ui dropdown intro-dashboard-step-4 header__nav-auth-item competitions__dropdown header__nav-auth-message',
              messagesOpen && 'active visible'
            )}
            tabIndex={0}
            onClick={() => {
              setMessagesOpen(!messagesOpen);
                    setUserMenuOpen(false);
            }}
          >
            <div className={cn('menu transition left', messagesOpen && 'visible')}>
              <div role="option" className="item competitions__dropdown">
                <Link className="competitions__dropdown-link" href="/community/faq">
                  <span>FAQ</span>
                </Link>
              </div>
              <div role="option" className="item competitions__dropdown">
                <Link className="competitions__dropdown-link" href="/community/submit-request">
                  <span>Support</span>
                </Link>
              </div>
            </div>
          </div>
          <div
            role="listbox"
            aria-expanded={userMenuOpen}
            className={cn(
              'ui dropdown intro-dashboard-step-2 header__nav-auth-item competitions__dropdown header__nav-auth-user',
              userMenuOpen && 'active visible'
            )}
            tabIndex={0}
            data-testid="nav-user-menu"
            onClick={() => {
              setUserMenuOpen(!userMenuOpen);
              setMessagesOpen(false);
                  }}
          >
            <div
              aria-atomic="true"
              aria-live="polite"
              role="alert"
              className="divider text"
              title={user ? user.email || user.username : 'User menu'}
            >
              {user ? shortDisplayName(user) || 'User menu' : 'User menu'}
            </div>
            <div className={cn('menu transition left', userMenuOpen && 'visible')}>
              {user && shortDisplayName(user) && (
                <>
                  <div role="option" className="item competitions__dropdown competitions__dropdown-section">
                    <div
                      className="competitions__dropdown-section-title"
                      style={{ width: '100%', textAlign: 'left', padding: '14px', display: 'flex', alignItems: 'center' }}
                    >
                      {shortDisplayName(user)}
                    </div>
                  </div>
                  <div className="divider competitions__dropdown-divider"></div>
                </>
              )}
              <div role="option" className="item competitions__dropdown">
                <Link className="competitions__dropdown-link" href="/profile/performance">
                  <span>Performance</span>
                </Link>
              </div>
              <div role="option" className="item competitions__dropdown">
                <Link className="competitions__dropdown-link" href="/profile/account/basic-details">
                  <span>Account</span>
                </Link>
              </div>
              <div role="option" className="item competitions__dropdown">
                <button
                  type="button"
                  className="competitions__dropdown-link"
                  style={{ background: 'none', border: 'none', width: '100%', textAlign: 'left', font: 'inherit', cursor: 'pointer' }}
                  onClick={() => {
                    setUserMenuOpen(false);
                    setLanguageOpen(true);
                  }}
                >
                  <span>Language</span>
                </button>
              </div>
              <div role="option" className="item competitions__dropdown">
                <Link className="competitions__dropdown-link" href="/agreements/privacy-policy">
                  <span>Privacy Policy</span>
                </Link>
              </div>
              <div role="option" className="item competitions__dropdown competitions__dropdown--logout">
                <a className="competitions__dropdown-link" href="/oauth2/sign_out">
                  <span>Sign Out</span>
                </a>
              </div>
            </div>
          </div>
        </div>
      </nav>
    </header>
    <LanguageDialog open={languageOpen} onOpenChange={setLanguageOpen} />
    </>
  );
}
