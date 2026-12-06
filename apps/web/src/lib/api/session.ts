export const THONG_BAO_HET_PHIEN = 'Phiên đăng nhập đã hết hạn. Đang chuyển về trang đăng nhập...';

export const phien = {
  daChuyenHuong: false,

  chuyenHuong(url: string): void {
    window.location.assign(url);
  },
};

export async function phienDaHetHan(baseUrl: string): Promise<boolean> {
  try {
    const res = await fetch(`${baseUrl}/oauth2/auth`, {
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'manual',
    });
    return res.status === 401;
  } catch {
    return false;
  }
}

export function veTrangDangNhap(): void {
  if (typeof window === 'undefined' || phien.daChuyenHuong) return;
  phien.daChuyenHuong = true;
  const { pathname, search, hash } = window.location;
  phien.chuyenHuong(`/oauth2/start?rd=${encodeURIComponent(pathname + search + hash)}`);
}
