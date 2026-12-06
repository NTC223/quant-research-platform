import { Badge, type BadgeProps } from '@/components/ui/badge';

const VARIANT_BY_STATUS: Record<string, BadgeProps['variant']> = {
  draft: 'secondary',
  active: 'success',
  archived: 'outline',
  submitted: 'default',
  pending: 'secondary',
  running: 'warning',
  completed: 'success',
  failed: 'destructive',
  cancelled: 'outline',
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge variant={VARIANT_BY_STATUS[status] ?? 'outline'}>{status}</Badge>;
}
