import type { Metadata } from 'next';
import './globals.css';
import '../../public/brain/fonts.css';
import '../../public/brain/8058.edb888e4.css';
import '../../public/brain/index.42b14c24.css';
import '../../public/brain/2902.0e9ea49b.chunk.css';
import '../../public/brain/6397.1388987c.chunk.css';
import '../../public/brain/1007.1d68730c.chunk.css';
import '../../public/brain/759.c69842ec.chunk.css';
import { Providers } from '@/components/providers';
import { ConditionalNavbar } from '@/components/layout/conditional-navbar';
import { Toaster } from '@/components/ui/sonner';

export const metadata: Metadata = {
  title: 'Alpha Platform - Quantitative Research & Backtesting',
  description: 'Build, test, and optimize your alpha strategies with powerful analytical tools and real-time insights.',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning style={{ height: '100%', margin: 0, padding: 0, overflow: 'clip' }}>
      <body suppressHydrationWarning style={{ height: '100%', margin: 0, padding: 0, overflow: 'clip' }}>
        <Providers>
          <div className="h-screen w-screen flex flex-col overflow-clip">
            <ConditionalNavbar />
            <main className="flex-1 min-h-0 overflow-y-auto overscroll-contain">{children}</main>
          </div>
          <Toaster 
            position="top-right"
            toastOptions={{
              style: {
                background: 'rgba(15, 23, 42, 0.95)',
                border: '1px solid rgba(255, 255, 255, 0.1)',
                color: '#e2e8f0',
              },
            }}
          />
        </Providers>
      </body>
    </html>
  );
}
