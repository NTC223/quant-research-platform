import { QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { makeQueryClient } from '@/lib/query-client';
import { server } from '@/test/msw/server';

import { ACCOUNT_NAV, AccountNav } from './account-nav';
import BasicDetailsPage from './basic-details/page';
import ChangePasswordPage from './change-password/page';
import { buildUpdatePasswordUrl } from './change-password/update-password-url';
import EducationPage from './education/page';
import EmploymentPage from './employment/page';
import LocationPage from './location/page';

vi.mock('next/navigation', () => ({
  usePathname: () => '/profile/account/location',
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

const userEvent = {
  setup: () => ({
    click: async (el: HTMLElement) => {
      fireEvent.click(el);
    },
    clear: async (el: HTMLElement) => {
      fireEvent.change(el, { target: { value: '' } });
    },
    type: async (el: HTMLElement, text: string) => {
      fireEvent.change(el, { target: { value: (el as HTMLInputElement).value + text } });
    },
  }),
};

function renderPage(ui: React.ReactElement) {
  return render(<QueryClientProvider client={makeQueryClient()}>{ui}</QueryClientProvider>);
}

describe('AccountNav', () => {
  it('đúng 5 mục theo thứ tự, không có Recruitment và Change Email', () => {
    expect(ACCOUNT_NAV.map((i) => i.label)).toEqual([
      'Basic Details', 'Location', 'Education', 'Employment', 'Change Password',
    ]);
    renderPage(<AccountNav />);
    expect(screen.queryByText('Recruitment')).not.toBeInTheDocument();
    expect(screen.queryByText('Change Email')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Location' })).toHaveAttribute('aria-current', 'page');
  });
});

describe('Location page (mẫu cho mọi form dùng SectionForm)', () => {
  it('điền sẵn dữ liệu, Save khóa tới khi tick certify, gửi đúng body rồi bỏ tick', async () => {
    let sent: unknown = null;
    server.use(
      http.put('*/api/v1/profile/location', async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ country: 'Japan', city: 'Tokyo' });
      }),
    );
    const user = userEvent.setup();
    renderPage(<LocationPage />);
    const country = await screen.findByLabelText(/Country/);
    expect(country).toHaveValue('Vietnam');
    const save = screen.getByRole('button', { name: 'Save' });
    expect(save).toBeDisabled();

    await user.clear(screen.getByLabelText('City'));
    await user.type(screen.getByLabelText('City'), 'Tokyo');
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    expect(save).toBeEnabled();
    await user.click(save);

    await waitFor(() => expect(sent).toEqual({ country: 'Vietnam', city: 'Tokyo' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Saved');
    expect(screen.getByRole('checkbox', { name: /I hereby certify/ })).not.toBeChecked();
    expect(save).toBeDisabled();
  });

  it('hiện thông điệp lỗi của API', async () => {
    server.use(
      http.put('*/api/v1/profile/location', () =>
        HttpResponse.json({ detail: 'country too long' }, { status: 422 }),
      ),
    );
    const user = userEvent.setup();
    renderPage(<LocationPage />);
    await screen.findByLabelText(/Country/);
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('country too long');
  });
});

describe('Basic Details page', () => {
  it('gửi số điện thoại đã chuẩn hóa (bỏ khoảng trắng) và ô trống thành null', async () => {
    let sent: Record<string, unknown> = {};
    server.use(
      http.put('*/api/v1/profile/basic', async ({ request }) => {
        sent = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    renderPage(<BasicDetailsPage />);
    const phone = await screen.findByLabelText(/Phone Number/);
    await user.clear(phone);
    await user.type(phone, '+84 942 364 996');
    await user.clear(screen.getByLabelText(/Official Full Legal Name/));
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent.phone).toBe('+84942364996'));
    expect(sent.legal_name).toBeNull();
    expect(sent.photo_url).toBeNull();
  });
});

describe('Education page', () => {
  it('GPA trống gửi null, có giá trị gửi số', async () => {
    let sent: Record<string, unknown> = {};
    server.use(
      http.put('*/api/v1/profile/education', async ({ request }) => {
        sent = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    renderPage(<EducationPage />);
    await user.type(await screen.findByLabelText('GPA'), '3.5');
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent.gpa).toBe(3.5));
    expect(sent.max_gpa).toBeNull();
    expect(sent.graduation_year).toBe(2027);
  });
});

describe('Employment page', () => {
  it('gửi lựa chọn Yes/No', async () => {
    let sent: unknown = null;
    server.use(
      http.put('*/api/v1/profile/employment', async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    renderPage(<EmploymentPage />);
    await user.click(await screen.findByRole('radio', { name: 'Yes' }));
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent).toEqual({ is_employed: true }));
  });
});

describe('Change Password page', () => {
  it('URL đổi mật khẩu đi qua Keycloak với kc_action=UPDATE_PASSWORD và quay về đúng trang', () => {
    const url = new URL(buildUpdatePasswordUrl('https://alpha.example.org'));
    expect(url.origin + url.pathname).toBe(
      'https://alpha.example.org/auth/realms/data-platform/protocol/openid-connect/auth',
    );
    expect(url.searchParams.get('client_id')).toBe('alpha-web');
    expect(url.searchParams.get('response_type')).toBe('code');
    expect(url.searchParams.get('kc_action')).toBe('UPDATE_PASSWORD');
    expect(url.searchParams.get('redirect_uri')).toBe(
      'https://alpha.example.org/profile/account/change-password',
    );
  });

  it('không có ô nhập mật khẩu nào trên trang', () => {
    renderPage(<ChangePasswordPage />);
    expect(screen.getByRole('button', { name: 'Change Password' })).toBeEnabled();
    expect(document.querySelector('input[type="password"]')).toBeNull();
  });

  it('quay về với kc_action_status=success thì báo đã đổi và xoá query khỏi URL', async () => {
    window.history.replaceState(null, '', '/profile/account/change-password?kc_action_status=success&code=x');
    renderPage(<ChangePasswordPage />);
    expect(await screen.findByRole('status')).toHaveTextContent('Password changed');
    expect(window.location.search).toBe('');
  });

  it('quay về với kc_action_status=error thì hiện lỗi', async () => {
    window.history.replaceState(null, '', '/profile/account/change-password?kc_action_status=error');
    renderPage(<ChangePasswordPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not change password');
  });
});


describe('Basic Details: ảnh đang upload', () => {
  it('Save bị khóa trong lúc upload và mở lại khi upload xong, lưu đúng URL mới', async () => {
    const NEW_URL = '/api/v1/community/uploads/3f2b8c1e-5a4d-4e6f-9b7a-1c2d3e4f5a6b.png';
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    let sent: Record<string, unknown> = {};
    server.use(
      http.post('*/api/v1/community/uploads', async () => {
        await gate;
        return HttpResponse.json({ url: NEW_URL }, { status: 201 });
      }),
      http.put('*/api/v1/profile/basic', async ({ request }) => {
        sent = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    renderPage(<BasicDetailsPage />);
    await screen.findByLabelText(/Phone Number/);
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    const save = screen.getByRole('button', { name: 'Save' });
    expect(save).toBeEnabled();

    const file = new File([new Uint8Array([1, 2, 3])], 'me.png', { type: 'image/png' });
    fireEvent.change(screen.getByLabelText('Profile photo file'), { target: { files: [file] } });
    await waitFor(() => expect(save).toBeDisabled());

    release();
    await waitFor(() => expect(save).toBeEnabled());
    await user.click(save);
    await waitFor(() => expect(sent.photo_url).toBe(NEW_URL));
  });
});

describe.each([
  ['Basic Details', BasicDetailsPage],
  ['Location', LocationPage],
  ['Education', EducationPage],
  ['Employment', EmploymentPage],
])('%s khi tải hồ sơ lỗi', (_name, Page) => {
  it('hiện thông báo lỗi thay vì khung trống', async () => {
    server.use(
      http.get('*/api/v1/profile', () => HttpResponse.json({ detail: 'profile boom' }, { status: 403 })),
    );
    renderPage(<Page />);
    expect(await screen.findByRole('alert')).toHaveTextContent('profile boom');
  });

  it('Phone: chỉ nhận số, 0xxxxxxxxx tối đa 10 số, gửi API dạng +84, hiện gợi ý mờ khi gõ +84', async () => {
    let sent: Record<string, unknown> = {};
    server.use(
      http.put('*/api/v1/profile/basic', async ({ request }) => {
        sent = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    renderPage(<BasicDetailsPage />);
    const phone = (await screen.findByLabelText(/Phone Number/)) as HTMLInputElement;

    await user.clear(phone);
    await user.type(phone, '09ab12-3456789999');
    expect(phone.value).toBe('0912345678');

    await user.clear(phone);
    await user.type(phone, '+84');
    expect(document.body.textContent).toContain('xxxxxxxxx');

    await user.clear(phone);
    await user.type(phone, '0912345678');
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent.phone).toBe('+84912345678'));
  });

  it('Phone chưa đủ số thì báo lỗi và không gọi API', async () => {
    let called = false;
    server.use(
      http.put('*/api/v1/profile/basic', async () => {
        called = true;
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    renderPage(<BasicDetailsPage />);
    const phone = await screen.findByLabelText(/Phone Number/);
    await user.clear(phone);
    await user.type(phone, '09123');
    await user.click(screen.getByRole('checkbox', { name: /I hereby certify/ }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/10 digits/);
    expect(called).toBe(false);
  });
});
