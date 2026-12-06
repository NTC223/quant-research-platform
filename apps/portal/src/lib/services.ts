import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  BarChart3,
  Database,
  Flower2,
  GitBranch,
  KeyRound,
  Search,
  Server,
  ShieldCheck,
  Terminal,
  Workflow,
  Zap,
} from 'lucide-react';

import type { Tile } from '@/lib/api';

export type StratumKey = 'orchestrate' | 'storage' | 'observe' | 'security' | 'other';

export interface Stratum {
  key: StratumKey;
  label: string;
  level: 1 | 2 | 3 | 4;
}

export const STRATA: readonly Stratum[] = [
  { key: 'orchestrate', label: 'Orchestration', level: 1 },
  { key: 'storage', label: 'Storage & query', level: 2 },
  { key: 'observe', label: 'Observability', level: 3 },
  { key: 'security', label: 'Security', level: 4 },
  { key: 'other', label: 'Other', level: 1 },
] as const;

export const SERVICE_META: Record<
  string,
  { stratum: StratumKey; icon: LucideIcon; title: string; description: string }
> = {
  airflow: {
    stratum: 'orchestrate',
    icon: Workflow,
    title: 'Airflow',
    description: 'Schedule and run pipelines',
  },
  flower: {
    stratum: 'orchestrate',
    icon: Flower2,
    title: 'Flower',
    description: 'Monitor Celery workers',
  },
  gitlab: {
    stratum: 'orchestrate',
    icon: GitBranch,
    title: 'GitLab',
    description: 'Source code and CI/CD',
  },
  minio: {
    stratum: 'storage',
    icon: Database,
    title: 'MinIO',
    description: 'Lakehouse object storage',
  },
  spark: {
    stratum: 'storage',
    icon: Zap,
    title: 'Spark',
    description: 'Processing and dbt model builds',
  },
  trino: {
    stratum: 'storage',
    icon: Search,
    title: 'Trino',
    description: 'Ad-hoc queries on Iceberg',
  },
  grafana: {
    stratum: 'observe',
    icon: Activity,
    title: 'Grafana',
    description: 'Dashboards and alerts',
  },
  superset: {
    stratum: 'observe',
    icon: BarChart3,
    title: 'Superset',
    description: 'BI dashboards on the lakehouse',
  },
  vault: {
    stratum: 'security',
    icon: KeyRound,
    title: 'Vault',
    description: 'Secret management',
  },
  rancher: {
    stratum: 'security',
    icon: Server,
    title: 'Rancher',
    description: 'Kubernetes cluster administration',
  },
  teleport: {
    stratum: 'security',
    icon: Terminal,
    title: 'Teleport',
    description: 'SSH and server access',
  },
  keycloak: {
    stratum: 'security',
    icon: ShieldCheck,
    title: 'Keycloak',
    description: 'Single sign-on and realms',
  },
};

export function groupTiles(tiles: Tile[]): { stratum: Stratum; tiles: Tile[] }[] {
  const result: { stratum: Stratum; tiles: Tile[] }[] = [];

  for (const stratum of STRATA) {
    const matchedTiles = tiles.filter((tile) => {
      const meta = SERVICE_META[tile.service];
      if (stratum.key === 'other') {
        return !meta || meta.stratum === 'other';
      }
      return meta?.stratum === stratum.key;
    });

    if (matchedTiles.length > 0) {
      result.push({ stratum, tiles: matchedTiles });
    }
  }

  return result;
}

export function serviceTitleForHost(host: string): string {
  const label = host.split('.')[0];
  return SERVICE_META[label]?.title ?? host;
}
