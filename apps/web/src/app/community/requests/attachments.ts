export const MAX_FILES = 5;
export const MAX_FILE_BYTES = 10 * 1024 * 1024;

export const ALLOWED_EXTENSIONS = [
  'png',
  'jpg',
  'jpeg',
  'gif',
  'webp',
  'pdf',
  'txt',
  'csv',
  'zip',
  'doc',
  'docx',
  'xls',
  'xlsx',
] as const;

export function validateAttachments(existing: File[], incoming: File[]): string | null {
  if (existing.length + incoming.length > MAX_FILES) {
    return 'You can attach up to 5 files';
  }

  for (const file of incoming) {
    if (file.size === 0) {
      return `${file.name} is empty`;
    }
    if (file.size > MAX_FILE_BYTES) {
      return `${file.name} is larger than 10 MB`;
    }
    const dotIndex = file.name.lastIndexOf('.');
    const ext = dotIndex === -1 ? '' : file.name.slice(dotIndex + 1).toLowerCase();
    if (!(ALLOWED_EXTENSIONS as readonly string[]).includes(ext)) {
      return `${file.name}: file type not allowed`;
    }
  }

  return null;
}

export function formatFileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    const mb = bytes / (1024 * 1024);
    return `${parseFloat(mb.toFixed(1))} MB`;
  }
  if (bytes >= 1024) {
    const kb = bytes / 1024;
    return `${parseFloat(kb.toFixed(1))} KB`;
  }
  return `${bytes} B`;
}
