// @vitest-environment node
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { requestDetailFixture } from '@/test/msw/requests.handlers';
import { server } from '@/test/msw/server';

import { addRequestComment, createRequest } from './requests-upload';

const file = (name: string, type = 'image/png') => new File([new Uint8Array([1, 2, 3])], name, { type });

describe('createRequest', () => {
  it('gửi multipart: các field + mọi file, trả RequestDetail', async () => {
    let form: FormData | undefined;
    server.use(
      http.post('*/api/v1/requests', async ({ request }) => {
        form = await request.formData();
        return HttpResponse.json(requestDetailFixture, { status: 201 });
      }),
    );
    const result = await createRequest(
      { help_type: 'bug', category: 'IQC', subject: 'S', description: 'D' },
      [file('a.png'), file('b.pdf', 'application/pdf')],
    );
    expect(result.id).toBe(requestDetailFixture.id);
    expect(form!.get('help_type')).toBe('bug');
    expect(form!.get('category')).toBe('IQC');
    expect(form!.get('subject')).toBe('S');
    expect(form!.get('description')).toBe('D');
    expect(form!.getAll('files').map((f) => (f as File).name)).toEqual(['a.png', 'b.pdf']);
  });

  it('ném lỗi với detail của server', async () => {
    server.use(
      http.post('*/api/v1/requests', () => HttpResponse.json({ detail: 'File type not allowed: .exe' }, { status: 415 })),
    );
    await expect(
      createRequest({ help_type: 'bug', category: 'IQC', subject: 'S', description: 'D' }, []),
    ).rejects.toThrow('File type not allowed: .exe');
  });
});

describe('addRequestComment', () => {
  it('gửi body + status (khi có) + file tới đúng request', async () => {
    let form: FormData | undefined;
    let url = '';
    server.use(
      http.post('*/api/v1/requests/:id/comments', async ({ request }) => {
        form = await request.formData();
        url = request.url;
        return HttpResponse.json(requestDetailFixture.comments![0], { status: 201 });
      }),
    );
    await addRequestComment(51443, { body: 'xin chao', status: 'solved' }, [file('c.png')]);
    expect(url).toMatch(/\/api\/v1\/requests\/51443\/comments$/);
    expect(form!.get('body')).toBe('xin chao');
    expect(form!.get('status')).toBe('solved');
    expect(form!.getAll('files')).toHaveLength(1);
  });

  it('không gửi trường status khi không truyền', async () => {
    let form: FormData | undefined;
    server.use(
      http.post('*/api/v1/requests/:id/comments', async ({ request }) => {
        form = await request.formData();
        return HttpResponse.json(requestDetailFixture.comments![0], { status: 201 });
      }),
    );
    await addRequestComment(51443, { body: 'xin chao' }, []);
    expect(form!.has('status')).toBe(false);
  });
});
