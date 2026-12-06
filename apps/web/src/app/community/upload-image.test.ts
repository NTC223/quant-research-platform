// @vitest-environment node
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';

import {
  MAX_IMAGE_BYTES,
  imageFilesFrom,
  uploadImage,
  validateImageFile,
} from './upload-image';

const png = (name = 'a.png') => new File([new Uint8Array([1, 2, 3])], name, { type: 'image/png' });

describe('validateImageFile', () => {
  it('chấp nhận png/jpeg/gif/webp', () => {
    for (const type of ['image/png', 'image/jpeg', 'image/gif', 'image/webp']) {
      expect(validateImageFile(new File(['x'], 'f', { type }))).toBeNull();
    }
  });

  it('từ chối loại không phải ảnh được hỗ trợ (kể cả svg)', () => {
    expect(validateImageFile(new File(['x'], 'f.txt', { type: 'text/plain' }))).toMatch(/png, jpeg, gif or webp/i);
    expect(validateImageFile(new File(['x'], 'f.svg', { type: 'image/svg+xml' }))).toMatch(/png, jpeg, gif or webp/i);
  });

  it('từ chối file > 5MB, nhận file đúng 5MB', () => {
    const big = new File([new Uint8Array(MAX_IMAGE_BYTES + 1)], 'b.png', { type: 'image/png' });
    const exact = new File([new Uint8Array(MAX_IMAGE_BYTES)], 'e.png', { type: 'image/png' });
    expect(validateImageFile(big)).toMatch(/5 MB/);
    expect(validateImageFile(exact)).toBeNull();
  });
});

describe('uploadImage', () => {
  it('POST multipart field "file" và trả url', async () => {
    let received: FormDataEntryValue | null = null;
    server.use(
      http.post('*/api/v1/community/uploads', async ({ request }) => {
        received = (await request.formData()).get('file');
        return HttpResponse.json({ url: '/api/v1/community/uploads/x.png' }, { status: 201 });
      }),
    );
    await expect(uploadImage(png())).resolves.toBe('/api/v1/community/uploads/x.png');
    expect(received).toBeInstanceOf(File);
    expect((received as unknown as File).name).toBe('a.png');
  });

  it('không gọi mạng khi file không hợp lệ', async () => {
    await expect(uploadImage(new File(['x'], 'f.txt', { type: 'text/plain' }))).rejects.toThrow(/png, jpeg, gif or webp/i);
  });

  it('ném lỗi với detail của server', async () => {
    server.use(
      http.post('*/api/v1/community/uploads', () =>
        HttpResponse.json({ detail: 'Image must be 5 MB or smaller' }, { status: 413 }),
      ),
    );
    await expect(uploadImage(png())).rejects.toThrow('Image must be 5 MB or smaller');
  });
});

describe('imageFilesFrom', () => {
  it('trả [] khi không có DataTransfer hoặc không có file ảnh (dán chữ thường)', () => {
    expect(imageFilesFrom(null)).toEqual([]);
    expect(imageFilesFrom({ files: [] } as unknown as DataTransfer)).toEqual([]);
    const txt = new File(['x'], 'f.txt', { type: 'text/plain' });
    expect(imageFilesFrom({ files: [txt] } as unknown as DataTransfer)).toEqual([]);
  });

  it('chỉ giữ file ảnh', () => {
    const img = png();
    const txt = new File(['x'], 'f.txt', { type: 'text/plain' });
    expect(imageFilesFrom({ files: [txt, img] } as unknown as DataTransfer)).toEqual([img]);
  });
});
