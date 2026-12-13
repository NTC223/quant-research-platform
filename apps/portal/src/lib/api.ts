import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import type { PolicyDoc } from '@/components/iam/policy-editor';

const BASE = `${process.env.NEXT_PUBLIC_API_URL ?? ''}/api/iam`;

export interface Tile {
  service: string;
  title: string;
  url: string;
}

export interface Me {
  sub: string;
  username: string;
  email: string;
  groups: string[];
  tiles: Tile[];
  can: { view: boolean; manageUsers: boolean; manageGroups: boolean; managePolicies: boolean };
}

export interface Catalog {
  actions: string[];
}

export interface ValidationItem {
  loc?: (string | number)[];
  msg?: string;
  type?: string;
}

export type IamDetail = string | ValidationItem[];

function detailMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((d) => {
      if (typeof d === 'string') return d;
      const item = d as ValidationItem;
      const where = item.loc?.filter((x) => x !== 'body').join('.');
      return where ? `${where}: ${item.msg ?? ''}` : (item.msg ?? '');
    });
    const joined = parts.filter(Boolean).join('; ');
    if (joined) return joined;
  }
  return fallback;
}

export class IamError extends Error {
  readonly status: number;
  readonly detail: IamDetail | undefined;
  readonly action?: string;

  constructor(status: number, detail?: IamDetail, action?: string) {
    super(detailMessage(detail, `HTTP ${status}`));
    this.name = 'IamError';
    this.status = status;
    this.detail = detail;
    this.action = action;
  }

  get readable(): string {
    return this.message;
  }
}

export async function iamFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body !== undefined && init?.body !== null && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await fetch(`${BASE}${path}`, { ...init, headers, credentials: 'same-origin' });
  if (!res.ok) {
    let body: { detail?: IamDetail; action?: string } = {};
    try {
      body = await res.json();
    } catch {
    }
    throw new IamError(res.status, body.detail, body.action);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const iamKeys = {
  me: ['iam', 'me'] as const,
  catalog: ['iam', 'catalog'] as const,
  health: ['iam', 'health'] as const,
};

export type HealthState = 'up' | 'sleeping' | 'degraded' | 'down' | 'unknown';

export interface ServiceHealth {
  state: HealthState;
  detail: string;
}

export interface HealthResponse {
  checked_at: string;
  services: Record<string, ServiceHealth>;
}

export function useHealth() {
  return useQuery({
    queryKey: iamKeys.health,
    queryFn: () => iamFetch<HealthResponse>('/health'),
    refetchInterval: 30_000,
    staleTime: 15_000,
  });
}

export function useMe() {
  return useQuery({ queryKey: iamKeys.me, queryFn: () => iamFetch<Me>('/me') });
}

export function useCatalog() {
  return useQuery({ queryKey: iamKeys.catalog, queryFn: () => iamFetch<Catalog>('/catalog') });
}

export interface UserSummary {
  id: string;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  enabled: boolean;
}
export interface UserDetail extends UserSummary {
  groups: string[];
  policies: string[];
}
export interface Effective {
  action: string;
  allowed: boolean;
  policy: string | null;
  statement: string | number | null;
  effect: string | null;
}
export interface GroupSummary {
  name: string;
  member_count: number;
}
export interface GroupDetail {
  name: string;
  members: { id: string; username: string; email: string }[];
  policies: string[];
}
export interface Policy {
  name: string;
  description: string;
  document: PolicyDoc;
  locked: boolean;
  created_at: string;
  updated_at: string;
}
export interface PolicyDetail extends Policy {
  attachments: { principal_type: 'user' | 'group'; principal_id: string }[];
}
export interface SimulateResult {
  allowed: boolean;
  policy: string | null;
  statement: string | number | null;
  effect: string | null;
}
export interface AuditEntry {
  id: number;
  at: string;
  actor_sub: string;
  actor_username: string;
  action: string;
  target: string;
  before: unknown;
  after: unknown;
}
export interface NewUser {
  username: string;
  email: string;
  first_name: string;
  last_name: string;
}

export const iamQ = {
  users: ['iam', 'users'] as const,
  user: (id: string) => ['iam', 'users', id] as const,
  effective: (id: string) => ['iam', 'users', id, 'effective'] as const,
  groups: ['iam', 'groups'] as const,
  group: (name: string) => ['iam', 'groups', name] as const,
  policies: ['iam', 'policies'] as const,
  policy: (name: string) => ['iam', 'policies', name] as const,
  audit: (limit: number, target: string) => ['iam', 'audit', limit, target] as const,
};

const enc = encodeURIComponent;
const send = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const useUsers = () =>
  useQuery({ queryKey: iamQ.users, queryFn: () => iamFetch<UserSummary[]>('/users') });
export const useUser = (id: string) =>
  useQuery({ queryKey: iamQ.user(id), queryFn: () => iamFetch<UserDetail>(`/users/${enc(id)}`) });
export const useUserEffective = (id: string) =>
  useQuery({
    queryKey: iamQ.effective(id),
    queryFn: () => iamFetch<Effective[]>(`/users/${enc(id)}/effective`),
  });
export const useGroups = () =>
  useQuery({ queryKey: iamQ.groups, queryFn: () => iamFetch<GroupSummary[]>('/groups') });
export const useGroup = (name: string) =>
  useQuery({ queryKey: iamQ.group(name), queryFn: () => iamFetch<GroupDetail>(`/groups/${enc(name)}`) });
export const usePolicies = () =>
  useQuery({ queryKey: iamQ.policies, queryFn: () => iamFetch<Policy[]>('/policies') });
export const usePolicy = (name: string) =>
  useQuery({
    queryKey: iamQ.policy(name),
    queryFn: () => iamFetch<PolicyDetail>(`/policies/${enc(name)}`),
  });
export const useAudit = (limit: number, target: string) =>
  useQuery({
    queryKey: iamQ.audit(limit, target),
    queryFn: () =>
      iamFetch<AuditEntry[]>(
        `/audit?limit=${limit}${target ? `&target=${enc(target)}` : ''}`
      ),
  });

function useInvalidate() {
  const qc = useQueryClient();
  return () =>
    qc.invalidateQueries({
      predicate: (q) => q.queryKey[0] === 'iam' && q.queryKey[1] !== 'catalog',
    });
}

export function useCreateUser() {
  const invalidate = useInvalidate();
  return async (u: NewUser) => {
    const r = await iamFetch<{ id: string; temporary_password: string }>('/users', send('POST', u));
    await invalidate();
    return r;
  };
}
export function useResetPassword() {
  return (id: string) =>
    iamFetch<{ temporary_password: string }>(`/users/${enc(id)}/reset-password`, send('POST'));
}

function useWrite<V>(fn: (v: V) => Promise<unknown>) {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: fn, onSuccess: invalidate });
}

export const useSetUserEnabled = () =>
  useWrite(({ id, enabled }: { id: string; enabled: boolean }) =>
    iamFetch(`/users/${enc(id)}`, send('PATCH', { enabled }))
  );
export const useDeleteUser = () =>
  useWrite((id: string) => iamFetch(`/users/${enc(id)}`, send('DELETE')));
export const useUserGroup = () =>
  useWrite(({ id, group, member }: { id: string; group: string; member: boolean }) =>
    iamFetch(`/users/${enc(id)}/groups/${enc(group)}`, send(member ? 'PUT' : 'DELETE'))
  );
export const useCreateGroup = () =>
  useWrite((name: string) => iamFetch('/groups', send('POST', { name })));
export const useDeleteGroup = () =>
  useWrite((name: string) => iamFetch(`/groups/${enc(name)}`, send('DELETE')));
export const useCreatePolicy = () =>
  useWrite((p: { name: string; description: string; document: PolicyDoc }) =>
    iamFetch('/policies', send('POST', p))
  );
export const useUpdatePolicy = () =>
  useWrite(({ name, ...body }: { name: string; description: string; document: PolicyDoc }) =>
    iamFetch(`/policies/${enc(name)}`, send('PUT', body))
  );
export const useDeletePolicy = () =>
  useWrite((name: string) => iamFetch(`/policies/${enc(name)}`, send('DELETE')));
export const useAttachment = () =>
  useWrite(
    ({
      attach,
      ...body
    }: {
      attach: boolean;
      policy: string;
      principal_type: 'user' | 'group';
      principal_id: string;
    }) => iamFetch('/attachments', send(attach ? 'PUT' : 'DELETE', body))
  );
export const useSimulate = () =>
  useMutation({
    mutationFn: (b: { user_id: string; action: string }) =>
      iamFetch<SimulateResult>('/simulate', send('POST', b)),
  });
