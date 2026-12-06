'use client';

import { useEffect, useState } from 'react';

export function useResolvedParams<T>(params: Promise<T>): T | null {
  const [resolved, setResolved] = useState<T | null>(null);

  useEffect(() => {
    let active = true;
    params.then((val) => {
      if (active) setResolved(val);
    });
    return () => {
      active = false;
    };
  }, [params]);

  return resolved;
}
