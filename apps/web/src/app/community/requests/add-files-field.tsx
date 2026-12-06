'use client';

import React, { useRef, useState } from 'react';
import { X } from 'lucide-react';

import { validateAttachments } from './attachments';

export interface AddFilesFieldProps {
  files: File[];
  onChange: (files: File[]) => void;
  error?: string | null;
  className?: string;
}

export function AddFilesField({
  files,
  onChange,
  error,
  className = '',
}: AddFilesFieldProps) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const handleIncomingFiles = (incoming: File[]) => {
    if (incoming.length === 0) return;
    const validationError = validateAttachments(files, incoming);
    if (validationError) {
      setLocalError(validationError);
      return;
    }
    setLocalError(null);
    onChange([...files, ...incoming]);
  };

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const incoming = Array.from(e.target.files ?? []);
    handleIncomingFiles(incoming);
    e.target.value = '';
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const incoming = Array.from(e.dataTransfer.files ?? []);
    handleIncomingFiles(incoming);
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
  };

  const handleRemove = (fileToRemove: File) => {
    setLocalError(null);
    onChange(files.filter((f) => f !== fileToRemove));
  };

  const displayError = localError || error;

  return (
    <div className={className}>
      <button
        type="button"
        role="button"
        onClick={() => fileInputRef.current?.click()}
        onDrop={handleDrop}
        onDragOver={handleDragOver}
        className="flex w-full flex-col items-center justify-center border border-dashed border-[#c4c8cc] bg-white px-3 py-6 text-sm text-[#1f73b7] hover:bg-[#f8f9f9]"
      >
        Add file <span className="text-[#68737d]">or drop files here</span>
      </button>

      <input
        ref={fileInputRef}
        type="file"
        multiple
        aria-label="Attach files"
        className="hidden"
        onChange={handleFileInputChange}
      />

      {files.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {files.map((file, idx) => (
            <div
              key={`${file.name}-${idx}`}
              className="inline-flex items-center gap-1.5 rounded bg-[#f1f1f1] px-2.5 py-1 text-xs text-[#333333]"
            >
              <span className="max-w-[200px] truncate">{file.name}</span>
              <button
                type="button"
                aria-label={`Remove ${file.name}`}
                onClick={() => handleRemove(file)}
                className="text-[#68737d] hover:text-[#333333]"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
      )}

      {displayError && (
        <div role="alert" className="mt-2 text-xs text-red-600">
          {displayError}
        </div>
      )}
    </div>
  );
}
