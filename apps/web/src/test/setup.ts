import '@testing-library/jest-dom/vitest';
import { afterAll, afterEach, vi } from 'vitest';

vi.mock('next/font/google', () => ({
  Montserrat: () => ({ className: 'font-montserrat-mock' }),
}));

import { server } from './msw/server';

server.listen({ onUnhandledRequest: 'error' });
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

if (typeof window !== 'undefined' && !window.ResizeObserver) {
  window.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
