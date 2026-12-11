'use client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from 'next-themes';
import { useEffect, useState } from 'react';

import { IamError } from '@/lib/api';
import { PoolDagError } from '@/lib/pool-dag';
import { jitteredRetryDelay } from '@/lib/retry';

function MockGate({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(process.env.NEXT_PUBLIC_API_MOCKING !== '1');
  useEffect(() => {
    if (process.env.NODE_ENV !== 'production' && process.env.NEXT_PUBLIC_API_MOCKING === '1') {
      void import('@/test/browser').then(({ startMocking }) => startMocking()).then(() => setReady(true));
    }
  }, []);
  return ready ? <>{children}</> : null;
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: (n, err) =>
              !((err instanceof IamError || err instanceof PoolDagError) && err.status < 500) && n < 2,
            retryDelay: jitteredRetryDelay,
            refetchOnWindowFocus: false,
          },
        },
      })
  );
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      disableTransitionOnChange
    >
      <QueryClientProvider client={client}>
        <MockGate>{children}</MockGate>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
