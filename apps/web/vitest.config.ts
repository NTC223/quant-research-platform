import path from 'node:path';

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    environmentMatchGlobs: [
      ['src/app/community/upload-image.test.ts', 'node'],
      ['src/lib/api/requests-upload.test.ts', 'node'],
    ],
    env: {
      NEXT_PUBLIC_API_URL: 'http://localhost:3000',
    },
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
  },
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
});
