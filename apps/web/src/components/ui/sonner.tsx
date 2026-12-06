'use client';

import * as React from 'react';
import * as Sonner from 'sonner';

import { cn } from '@/lib/utils';

const Toaster = ({ className, ...props }: React.ComponentProps<typeof Sonner.Toaster>) => {
  return (
    <Sonner.Toaster
      className={cn('toaster group', className)}
      toastOptions={{
        classNames: {
          toast:
            'group toast group-[.toaster]:bg-background group-[.toaster]:text-foreground group-[.toaster]:border-border group-[.toaster]:shadow-lg',
          description: 'group-[.toast]:text-muted-foreground',
          actionButton: 'group-[.toast]:bg-primary group-[.toast]:text-primary-foreground',
          cancelButton: 'group-[.toast]:bg-muted group-[.toast]:text-muted-foreground',
          error: 'group toast group-[.toaster]:bg-destructive group-[.toaster]:text-destructive-foreground',
          success: 'group toast group-[.toaster]:bg-green-500 group-[.toaster]:text-white',
        },
      }}
      {...props}
    />
  );
};

export { Toaster };
