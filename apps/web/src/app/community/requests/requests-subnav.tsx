import Link from 'next/link';

export function RequestsSubnav() {
  return (
    <div className="bg-[#f1f1f1]">
      <div className="mx-auto flex max-w-[1160px] items-center px-4">
        <Link
          href="/community/requests"
          className="inline-block border-b-[3px] border-[#00b0ff] py-3.5 text-sm font-semibold text-[#333333]"
        >
          Requests
        </Link>
      </div>
    </div>
  );
}
