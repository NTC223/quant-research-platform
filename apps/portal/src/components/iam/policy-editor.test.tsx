import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import { PolicyEditor, patternMatches, type PolicyDoc } from './policy-editor';
import { CATALOG } from '@/test/handlers';

function Harness({
  initial,
  onDoc,
  onValid,
}: {
  initial: PolicyDoc;
  onDoc?: (d: PolicyDoc) => void;
  onValid?: (valid: boolean) => void;
}) {
  const [v, setV] = useState(initial);
  return (
    <PolicyEditor
      value={v}
      onChange={(d) => {
        setV(d);
        onDoc?.(d);
      }}
      onValidityChange={onValid}
      catalog={CATALOG}
    />
  );
}

const EMPTY: PolicyDoc = {
  Version: '2026-10-09',
  Statement: [{ Effect: 'Allow', Action: [], Resource: '*' }],
};

const openTab = (name: string) => fireEvent.mouseDown(screen.getByRole('tab', { name }), { button: 0 });
const json = () => (screen.getByLabelText('Policy JSON') as HTMLTextAreaElement).value;

describe('PolicyEditor', () => {
  it('tick airflow:Access ở Form thì JSON chứa nó', () => {
    render(<Harness initial={EMPTY} />);
    fireEvent.click(screen.getByLabelText('airflow:Access'));
    openTab('JSON');
    expect(JSON.parse(json()).Statement[0].Action).toEqual(['airflow:Access']);
  });

  it('sửa JSON thêm vault:* thì Form hiện Vault được chọn', () => {
    render(<Harness initial={EMPTY} />);
    openTab('JSON');
    const doc: PolicyDoc = { Version: '2026-10-09', Statement: [{ Effect: 'Allow', Action: 'vault:*', Resource: '*' }] };
    fireEvent.change(screen.getByLabelText('Policy JSON'), { target: { value: JSON.stringify(doc) } });
    openTab('Form');
    expect(screen.getByLabelText('vault:Access')).toBeChecked();
    expect(screen.getByLabelText('Select all vault')).toBeChecked();
    expect(screen.getByLabelText('airflow:Access')).not.toBeChecked();
  });

  it('Action "*" = chọn mọi action trong danh mục', () => {
    const doc: PolicyDoc = { Version: '2026-10-09', Statement: [{ Effect: 'Allow', Action: '*', Resource: '*' }] };
    render(<Harness initial={doc} />);
    for (const a of CATALOG) expect(screen.getByLabelText(a)).toBeChecked();
  });

  it('JSON hỏng: báo lỗi tại chỗ, Form giữ nguyên', () => {
    const doc: PolicyDoc = { Version: '2026-10-09', Statement: [{ Effect: 'Allow', Action: ['spark:Access'], Resource: '*' }] };
    render(<Harness initial={doc} />);
    openTab('JSON');
    fireEvent.change(screen.getByLabelText('Policy JSON'), { target: { value: '{"Version": ' } });
    expect(screen.getByRole('alert')).toHaveTextContent(/JSON/);
    openTab('Form');
    expect(screen.getByLabelText('spark:Access')).toBeChecked();
  });

  it('bỏ tick một action khỏi vault:* thì wildcard được bung, không mất action khác', () => {
    const seen: PolicyDoc[] = [];
    const doc: PolicyDoc = {
      Version: '2026-10-09',
      Statement: [{ Effect: 'Allow', Action: ['vault:*', 'spark:Access'], Resource: '*' }],
    };
    render(<Harness initial={doc} onDoc={(d) => seen.push(d)} />);
    fireEvent.click(screen.getByLabelText('vault:Access'));
    expect(seen.at(-1)!.Statement[0].Action).toEqual(['spark:Access']);
  });

  it('khoá lạ (Sid, Condition) và pattern ngoài danh mục không bị Form xoá', () => {
    const seen: PolicyDoc[] = [];
    const doc = {
      Version: '2026-10-09',
      Statement: [
        { Sid: 'X', Effect: 'Allow', Action: ['future:Thing'], Resource: '*', Condition: { a: 1 } },
      ],
    } as PolicyDoc;
    render(<Harness initial={doc} onDoc={(d) => seen.push(d)} />);
    fireEvent.click(screen.getByLabelText('spark:Access'));
    const st = seen.at(-1)!.Statement[0] as Record<string, unknown>;
    expect(st.Sid).toBe('X');
    expect(st.Condition).toEqual({ a: 1 });
    expect(st.Action).toEqual(['future:Thing', 'spark:Access']);
  });

  it('đổi Effect sang Deny, thêm và xoá câu lệnh', () => {
    const seen: PolicyDoc[] = [];
    render(<Harness initial={EMPTY} onDoc={(d) => seen.push(d)} />);
    fireEvent.change(screen.getByLabelText('Statement 1 effect'), { target: { value: 'Deny' } });
    expect(seen.at(-1)!.Statement[0].Effect).toBe('Deny');
    fireEvent.click(screen.getByRole('button', { name: 'Add statement' }));
    expect(seen.at(-1)!.Statement).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: 'Delete statement 2' }));
    expect(seen.at(-1)!.Statement).toHaveLength(1);
  });

  it('báo trang cha khi JSON hỏng và khi sửa lại', () => {
    const seen: boolean[] = [];
    render(<Harness initial={EMPTY} onValid={(v) => seen.push(v)} />);
    expect(seen.at(-1)).toBe(true);
    openTab('JSON');
    fireEvent.change(screen.getByLabelText('Policy JSON'), { target: { value: '{"Version": ' } });
    expect(seen.at(-1)).toBe(false);
    fireEvent.change(screen.getByLabelText('Policy JSON'), { target: { value: JSON.stringify(EMPTY) } });
    expect(seen.at(-1)).toBe(true);
  });

  it('patternMatches gộp chuỗi * (nhanh, cùng nghĩa với một *)', () => {
    const start = Date.now();
    for (const a of CATALOG) expect(patternMatches('*'.repeat(100) + ':Access', a)).toBe(a.endsWith(':Access'));
    expect(Date.now() - start).toBeLessThan(1000);
    for (const a of CATALOG) expect(patternMatches('a**s', a)).toBe(patternMatches('a*s', a));
  });
});
