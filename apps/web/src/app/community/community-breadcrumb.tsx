import Link from 'next/link';

export interface BreadcrumbSegment {
  label: string;
  href?: string;
}

export function CommunityBreadcrumb({
  segments,
  right,
}: {
  segments: BreadcrumbSegment[];
  right?: React.ReactNode;
}) {
  return (
    <div className="border-b border-[#e9ebed] bg-[#f8f9f9]">
      <div className="mx-auto flex max-w-[1160px] items-center justify-between gap-4 px-4 py-4">
        <div className="min-w-0 truncate text-sm text-[#68737d]">
          {segments.map((segment, i) => (
            <span key={i}>
              {i > 0 && <span className="mx-1.5">&gt;</span>}
              {segment.href ? (
                <Link href={segment.href} className="text-[#333333] hover:underline">
                  {segment.label}
                </Link>
              ) : (
                <span className="text-[#333333]">{segment.label}</span>
              )}
            </span>
          ))}
        </div>
        {right}
      </div>
    </div>
  );
}
