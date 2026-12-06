import { renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { useDebouncedValue } from './use-debounced-value';

describe('useDebouncedValue', () => {
  it('trả giá trị cũ ngay lập tức, giá trị mới sau khi ổn định đủ delay', async () => {
    const { result, rerender } = renderHook(
      ({ value }: { value: string }) => useDebouncedValue(value, 20),
      { initialProps: { value: 'a' } },
    );

    expect(result.current).toBe('a');

    rerender({ value: 'ab' });
    expect(result.current).toBe('a');

    await waitFor(() => expect(result.current).toBe('ab'), { timeout: 500 });
  });

  it('reset timer khi giá trị đổi liên tục trước khi delay hết', async () => {
    const { result, rerender } = renderHook(
      ({ value }: { value: string }) => useDebouncedValue(value, 30),
      { initialProps: { value: 'a' } },
    );

    rerender({ value: 'ab' });
    await new Promise((r) => setTimeout(r, 15));
    rerender({ value: 'abc' });

    expect(result.current).toBe('a');
    await waitFor(() => expect(result.current).toBe('abc'), { timeout: 500 });
  });
});
