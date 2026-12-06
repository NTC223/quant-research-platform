import type { expect } from 'vitest';

import type { TestingLibraryMatchers } from '@testing-library/jest-dom/matchers';

declare module 'vitest' {
  interface Assertion<T = unknown>
    extends TestingLibraryMatchers<ReturnType<typeof expect.stringContaining>, T> {}

  interface AsymmetricMatchersContaining
    extends TestingLibraryMatchers<ReturnType<typeof expect.stringContaining>, void> {}
}
