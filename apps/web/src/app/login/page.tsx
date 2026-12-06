import { redirect } from 'next/navigation';

export default function LoginPage() {
  redirect('/oauth2/sign_out?rd=%2F');
}
