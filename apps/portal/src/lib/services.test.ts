import { describe, expect, it } from 'vitest';

import { tiles } from '@/test/handlers';
import { groupTiles, serviceTitleForHost } from './services';

describe('groupTiles', () => {
  it('giữ thứ tự tầng và thứ tự API trong tầng', () => {
    const input = tiles(['spark', 'airflow', 'grafana', 'trino', 'flower', 'minio']);
    const grouped = groupTiles(input);
    expect(grouped.map((g) => g.stratum.label)).toEqual([
      'Orchestration',
      'Storage & query',
      'Observability',
    ]);
    expect(grouped.map((g) => g.tiles.map((t) => t.service))).toEqual([
      ['airflow', 'flower'],
      ['spark', 'trino', 'minio'],
      ['grafana'],
    ]);
  });

  it('ẩn tầng không có ô', () => {
    const input = tiles(['vault']);
    const grouped = groupTiles(input);
    expect(grouped).toHaveLength(1);
    expect(grouped[0].stratum.label).toBe('Security');
    expect(grouped[0].tiles.map((t) => t.service)).toEqual(['vault']);
  });

  it('rancher là công cụ quản trị cụm, nằm ở tầng Bảo mật', () => {
    const grouped = groupTiles(tiles(['vault', 'rancher', 'keycloak']));
    expect(grouped.map((g) => g.stratum.label)).toEqual(['Security']);
    expect(grouped[0].tiles.map((t) => t.service)).toEqual(['vault', 'rancher', 'keycloak']);
    expect(serviceTitleForHost('rancher.sunstack.org')).toBe('Rancher');
  });

  it('teleport cạnh rancher ở tầng Bảo mật; gitlab ở tầng Điều phối', () => {
    const grouped = groupTiles(tiles(['airflow', 'gitlab', 'vault', 'rancher', 'teleport', 'keycloak']));
    expect(grouped.map((g) => g.stratum.label)).toEqual(['Orchestration', 'Security']);
    expect(grouped[0].tiles.map((t) => t.service)).toEqual(['airflow', 'gitlab']);
    expect(grouped[1].tiles.map((t) => t.service)).toEqual(['vault', 'rancher', 'teleport', 'keycloak']);
    expect(serviceTitleForHost('gitlab.sunstack.org')).toBe('GitLab');
    expect(serviceTitleForHost('teleport.sunstack.org')).toBe('Teleport');
  });

  it('superset ở tầng Quan sát, ngay sau grafana', () => {
    const grouped = groupTiles(tiles(['grafana', 'superset']));
    expect(grouped.map((g) => g.stratum.label)).toEqual(['Observability']);
    expect(grouped[0].tiles.map((t) => t.service)).toEqual(['grafana', 'superset']);
    expect(serviceTitleForHost('superset.sunstack.org')).toBe('Superset');
  });

  it('service lạ vào tầng Khác, ở cuối', () => {
    const input = [
      { service: 'lạ', title: 'Lạ', url: 'https://la.sunstack.org' },
      ...tiles(['airflow']),
    ];
    const grouped = groupTiles(input);
    expect(grouped.map((g) => g.stratum.label)).toEqual(['Orchestration', 'Other']);
    expect(grouped[1].tiles.map((t) => t.service)).toEqual(['lạ']);
  });

  it('rỗng trả về mảng rỗng', () => {
    expect(groupTiles([])).toEqual([]);
  });
});

describe('serviceTitleForHost', () => {
  it('tra nhãn đầu của host trong SERVICE_META', () => {
    expect(serviceTitleForHost('minio.sunstack.org')).toBe('MinIO');
  });

  it('host lạ trả lại nguyên host', () => {
    expect(serviceTitleForHost('foo.sunstack.org')).toBe('foo.sunstack.org');
  });
});
