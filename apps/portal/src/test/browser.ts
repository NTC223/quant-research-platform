import { http, HttpResponse } from 'msw';
import { setupWorker } from 'msw/browser';

import { poolDagHandlers } from '@/test/fixtures/pool-dag';

const tile = (service: string, title: string) => ({ service, title, url: `https://${service}.sunstack.org` });

const me = {
  sub: 'u-admin',
  username: 'admin',
  email: 'admin@sunstack.org',
  groups: ['Admin'],
  tiles: [
    tile('airflow', 'Airflow'),
    tile('flower', 'Flower'),
    tile('spark', 'Spark'),
    tile('trino', 'Trino'),
    tile('minio', 'MinIO'),
    tile('grafana', 'Grafana'),
    tile('vault', 'Vault'),
    tile('rancher', 'Rancher'),
  ],
  can: { view: true, manageUsers: true, manageGroups: true, managePolicies: true },
};

const users = [
  { id: 'u-1', username: 'alice', email: 'alice@sunstack.org', first_name: 'Alice', last_name: 'A', enabled: true, groups: ['Admin'] },
  { id: 'u-2', username: 'bob', email: 'bob@sunstack.org', first_name: 'Bob', last_name: 'B', enabled: true, groups: ['DataEngineer'] },
];

export async function startMocking(): Promise<void> {
  const worker = setupWorker(
    http.get('*/api/iam/me', () => HttpResponse.json(me)),
    http.get('*/api/iam/users', () => HttpResponse.json(users)),
    http.get('*/api/iam/groups', () => HttpResponse.json([{ name: 'Admin', member_count: 1 }])),
    ...poolDagHandlers()
  );
  await worker.start({ onUnhandledRequest: 'bypass' });
}
