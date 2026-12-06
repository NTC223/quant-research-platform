import type { RequestStatus } from './request-constants';
import { STATUS_LABELS } from './request-constants';

const STATUS_COLORS: Record<RequestStatus, string> = {
  open: 'bg-[#e34f32]',
  awaiting_reply: 'bg-[#1f73b7]',
  solved: 'bg-[#68737d]',
};

export function StatusBadge({ status }: { status: RequestStatus }) {
  return (
    <span
      data-status={status}
      className={`inline-flex items-center rounded px-2 py-0.5 text-xs font-semibold text-white ${STATUS_COLORS[status]}`}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}
