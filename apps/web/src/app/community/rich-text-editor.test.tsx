import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { RichTextEditor } from './rich-text-editor';
import { uploadImage } from './upload-image';

vi.mock('./upload-image', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./upload-image')>()),
  uploadImage: vi.fn(),
}));
const mockUpload = vi.mocked(uploadImage);
beforeEach(() => {
  mockUpload.mockReset();
});

Range.prototype.getClientRects = () => ({ length: 0, item: () => null, [Symbol.iterator]: [][Symbol.iterator] }) as unknown as DOMRectList;
Range.prototype.getBoundingClientRect = () => new DOMRect();
document.elementFromPoint = () => null;

const png = () => new File([new Uint8Array([1, 2, 3])], 'shot.png', { type: 'image/png' });

function setup() {
  const onChange = vi.fn();
  const onUploadingChange = vi.fn();
  render(<RichTextEditor value="" onChange={onChange} onUploadingChange={onUploadingChange} />);
  const input = screen.getByLabelText('Upload image') as HTMLInputElement;
  return { onChange, onUploadingChange, input };
}

describe('RichTextEditor — upload ảnh', () => {
  it('chọn file: gọi uploadImage rồi chèn markdown ảnh với URL trả về, báo uploading true -> false', async () => {
    mockUpload.mockResolvedValue('/api/v1/community/uploads/x.png');
    const { onChange, onUploadingChange, input } = setup();
    const file = png();
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() =>
      expect(onChange).toHaveBeenLastCalledWith(expect.stringContaining('![shot.png](/api/v1/community/uploads/x.png)')),
    );
    expect(mockUpload).toHaveBeenCalledWith(file);
    expect(onUploadingChange).toHaveBeenCalledWith(true);
    await waitFor(() => expect(onUploadingChange).toHaveBeenLastCalledWith(false));
  });

  it('upload lỗi: hiện alert với message lỗi, không chèn gì, uploading về false', async () => {
    mockUpload.mockRejectedValue(new Error('Image must be 5 MB or smaller'));
    const { onChange, onUploadingChange, input } = setup();
    fireEvent.change(input, { target: { files: [png()] } });

    expect(await screen.findByRole('alert')).toHaveTextContent('Image must be 5 MB or smaller');
    expect(onChange).not.toHaveBeenCalledWith(expect.stringContaining('!['));
    await waitFor(() => expect(onUploadingChange).toHaveBeenLastCalledWith(false));
  });

  it('chọn hai ảnh cùng lúc: cả hai đều được chèn', async () => {
    mockUpload
      .mockResolvedValueOnce('/api/v1/community/uploads/1.png')
      .mockResolvedValueOnce('/api/v1/community/uploads/2.png');
    const { onChange, input } = setup();
    fireEvent.change(input, { target: { files: [png(), png()] } });
    await waitFor(() => {
      const md = onChange.mock.lastCall?.[0] ?? '';
      expect(md).toContain('/api/v1/community/uploads/1.png');
      expect(md).toContain('/api/v1/community/uploads/2.png');
    });
  });
});
