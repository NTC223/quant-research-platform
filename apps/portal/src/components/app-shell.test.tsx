import { fireEvent, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { AppShell, breadcrumbs, LOGOUT_HREF, PORTAL_NAV } from './app-shell';
import { adminMe, BASE, dataEngineerMe, server } from '@/test/handlers';
import { renderWithClient } from '@/test/render';

let mockPathname: string | null = '/';

vi.mock('next/navigation', () => ({
  usePathname: () => mockPathname,
}));

beforeEach(() => {
  mockPathname = '/';
});

describe('breadcrumbs', () => {
  it('breadcrumbs("/iam/groups/Data%20Eng") giai ma ten nhom dung', () => {
    expect(breadcrumbs('/iam/groups/Data%20Eng')).toEqual([
      { label: 'IAM', href: '/iam' },
      { label: 'Groups', href: '/iam/groups' },
      { label: 'Data Eng', href: '/iam/groups/Data%20Eng' },
    ]);
  });

  it('breadcrumbs("/iam/users/u-1") co doan cuoi la Chi tiet', () => {
    const crumbs = breadcrumbs('/iam/users/u-1');
    expect(crumbs.at(-1)?.label).toBe('Details');
    expect(crumbs.at(-1)?.href).toBe('/iam/users/u-1');
  });

  it('breadcrumbs(null) va breadcrumbs("/") tra ve mang rong', () => {
    expect(breadcrumbs(null)).toEqual([]);
    expect(breadcrumbs('/')).toEqual([]);
    expect(breadcrumbs('')).toEqual([]);
  });

  it('breadcrumbs voi ky tu % khong hop le roi ve chuoi goc', () => {
    const crumbs = breadcrumbs('/iam/groups/100%');
    expect(crumbs.at(-1)?.label).toBe('100%');
  });
});

describe('AppShell', () => {
  function shell() {
    return renderWithClient(
      <AppShell>
        <div>Noi dung chinh</div>
      </AppShell>
    );
  }

  it('renders dark sidebar with nav groups', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)));
    shell();

    const iamLink = await screen.findByRole('link', { name: 'IAM' });
    expect(iamLink).toHaveAttribute('href', '/iam');
    expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/');
    expect(screen.getByRole('link', { name: 'Pool DAG' })).toHaveAttribute('href', '/pool-dag');
    expect(screen.getByText('Operations')).toBeInTheDocument();
    expect(screen.getByText('Administration')).toBeInTheDocument();
    expect(screen.getByText('Internal Portal')).toBeInTheDocument();
    expect(screen.getByText('Noi dung chinh')).toBeInTheDocument();
  });

  it('hides IAM and its group without me.can.view', async () => {
    server.use(
      http.get(`${BASE}/me`, () =>
        HttpResponse.json({ ...dataEngineerMe, can: { ...dataEngineerMe.can, view: false } })
      )
    );
    shell();

    await screen.findByText(dataEngineerMe.username);
    expect(screen.queryByRole('link', { name: 'IAM' })).not.toBeInTheDocument();
    expect(screen.queryByText('Administration')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Pool DAG' })).toBeInTheDocument();
  });

  it('marks active item with aria-current', async () => {
    mockPathname = '/pool-dag';
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)));
    shell();

    await screen.findByRole('link', { name: 'IAM' });
    expect(screen.getByRole('link', { name: 'Pool DAG' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Home' })).not.toHaveAttribute('aria-current');
    expect(screen.getByRole('link', { name: 'IAM' })).not.toHaveAttribute('aria-current');
  });

  it('marks IAM active under /iam/*', async () => {
    mockPathname = '/iam/users/u-1';
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)));
    shell();

    await screen.findByText('admin');
    const nav = screen.getByRole('navigation', { name: 'Portal navigation' });
    expect(within(nav).getByRole('link', { name: 'IAM' })).toHaveAttribute('aria-current', 'page');
  });

  it('footer shows username and logout link', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)));
    shell();

    expect(await screen.findByText('admin')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Log out' })).toHaveAttribute('href', LOGOUT_HREF);
    expect(screen.getByRole('button', { name: 'Toggle light/dark theme' })).toBeInTheDocument();
  });

  it('renders sidebar prop inside the shell', () => {
    renderWithClient(
      <AppShell sidebar={<div>Sub-item</div>}>
        <div>x</div>
      </AppShell>
    );
    expect(screen.getByText('Sub-item')).toBeInTheDocument();
  });

  it('mobile button toggles the sidebar', async () => {
    server.use(http.get(`${BASE}/me`, () => HttpResponse.json(adminMe)));
    shell();

    const toggle = screen.getByRole('button', { name: 'Open navigation' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(screen.getByRole('button', { name: 'Close navigation' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('exports PORTAL_NAV with the pool-dag entry', () => {
    const items = PORTAL_NAV.flatMap((g) => g.items);
    expect(items.map((i) => i.href)).toEqual(['/', '/pool-dag', '/iam']);
  });
});
