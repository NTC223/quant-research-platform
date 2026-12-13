import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';

export const BASE = 'http://localhost:3000/api/iam';

const SERVICES: Record<string, string> = {
  airflow: 'Airflow',
  flower: 'Flower',
  minio: 'MinIO',
  spark: 'Spark',
  trino: 'Trino',
  grafana: 'Grafana',
  superset: 'Superset',
  vault: 'Vault',
  rancher: 'Rancher',
  gitlab: 'GitLab',
  teleport: 'Teleport',
  keycloak: 'Keycloak',
};

export function tiles(names: string[]) {
  return names.map((service) => ({
    service,
    title: SERVICES[service],
    url: `https://${service}.sunstack.org`,
  }));
}

export const dataEngineerMe = {
  sub: 'u-de',
  username: 'de1',
  email: 'de1@sunstack.org',
  groups: ['DataEngineer'],
  tiles: tiles(['airflow', 'flower', 'spark', 'trino', 'minio', 'grafana']),
  can: { view: false, manageUsers: false, manageGroups: false, managePolicies: false },
};

export const adminMe = {
  sub: 'u-admin',
  username: 'admin',
  email: 'admin@sunstack.org',
  groups: ['Admin'],
  tiles: tiles(['airflow', 'flower', 'gitlab', 'minio', 'spark', 'trino', 'grafana', 'vault', 'rancher', 'teleport', 'keycloak']),
  can: { view: true, manageUsers: true, manageGroups: true, managePolicies: true },
};

export const CATALOG = [
  'portal:Access',
  'airflow:Access',
  'flower:Access',
  'minio:Access',
  'spark:Access',
  'trino:Access',
  'grafana:Access',
  'vault:Access',
  'rancher:Access',
  'gitlab:Access',
  'teleport:Access',
  'keycloak:Admin',
  'iam:View',
  'iam:ManageUsers',
  'iam:ManageGroups',
  'iam:ManagePolicies',
  'superset:Access',
];

export const users = [
  { id: 'u-1', username: 'alice', email: 'alice@sunstack.org', first_name: 'Alice', last_name: 'A', enabled: true },
  { id: 'u-2', username: 'bob', email: 'bob@sunstack.org', first_name: 'Bob', last_name: 'B', enabled: false },
];

export const groups = [
  { name: 'Admin', member_count: 1 },
  { name: 'DataEngineer', member_count: 2 },
];

export const policies = [
  {
    name: 'AdministratorAccess',
    description: 'Full access',
    document: { Version: '2026-10-09', Statement: [{ Effect: 'Allow', Action: '*', Resource: '*' }] },
    locked: true,
    created_at: '2026-10-09T00:00:00Z',
    updated_at: '2026-10-09T00:00:00Z',
  },
  {
    name: 'DataEngineerAccess',
    description: 'Data engineer',
    document: {
      Version: '2026-10-09',
      Statement: [{ Effect: 'Allow', Action: ['airflow:Access', 'spark:Access'], Resource: '*' }],
    },
    locked: false,
    created_at: '2026-10-09T00:00:00Z',
    updated_at: '2026-10-09T00:00:00Z',
  },
];

export const handlers = [
  http.get(`${BASE}/me`, () => HttpResponse.json(dataEngineerMe)),
  http.get(`${BASE}/catalog`, () => HttpResponse.json({ actions: CATALOG })),
  http.get(`${BASE}/users`, () => HttpResponse.json(users)),
  http.get(`${BASE}/groups`, () => HttpResponse.json(groups)),
  http.get(`${BASE}/health`, () =>
    HttpResponse.json({ checked_at: '2026-12-13T10:00:00Z', services: {} })
  ),
];

export const server = setupServer(...handlers);
