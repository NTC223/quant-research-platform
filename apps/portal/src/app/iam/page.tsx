import { redirect } from 'next/navigation';

export default function IamIndex() {
  redirect('/iam/users');
}
