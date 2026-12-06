import { AccountNav } from './account-nav';

export default function AccountLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid gap-8 rounded-sm bg-white p-8 md:grid-cols-[minmax(0,460px)_1fr] md:px-24">
      <div>{children}</div>
      <div className="md:pl-16 md:pt-16">
        <AccountNav />
      </div>
    </div>
  );
}
