'use client';

import { useEffect, useRef, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { NativeSelect } from '@/components/ui/native-select';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

export interface PolicyStatement {
  Sid?: string;
  Effect: 'Allow' | 'Deny';
  Action: string | string[];
  Resource: string | string[];
  [extra: string]: unknown;
}

export interface PolicyDoc {
  Version: string;
  Statement: PolicyStatement[];
  [extra: string]: unknown;
}

export const POLICY_VERSION = '2026-10-09';

const toList = (a: string | string[] | undefined): string[] =>
  Array.isArray(a) ? a : typeof a === 'string' ? [a] : [];

export function patternMatches(pattern: string, action: string): boolean {
  const re = new RegExp(
    '^' + pattern.replace(/\*+/g, '*').split('*').map((p) => p.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*') + '$',
    'i'
  );
  return re.test(action);
}

const serviceOf = (action: string) => action.split(':')[0];

function selectedActions(stmt: PolicyStatement, catalog: string[]): Set<string> {
  const pats = toList(stmt.Action);
  return new Set(catalog.filter((a) => pats.some((p) => patternMatches(p, a))));
}

function rewriteActions(stmt: PolicyStatement, selected: Set<string>, catalog: string[]): string[] {
  const kept = toList(stmt.Action).filter((p) => {
    const hits = catalog.filter((a) => patternMatches(p, a));
    return hits.every((a) => selected.has(a));
  });
  const extra = catalog.filter(
    (a) => selected.has(a) && !kept.some((p) => patternMatches(p, a))
  );
  return [...kept, ...extra];
}

function parseDoc(text: string): { doc?: PolicyDoc; error?: string } {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch (e) {
    return { error: `Invalid JSON: ${(e as Error).message}` };
  }
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    return { error: 'JSON must be an object with Version and Statement' };
  }
  const o = raw as Record<string, unknown>;
  if (
    !Array.isArray(o.Statement) ||
    !o.Statement.every((s) => typeof s === 'object' && s !== null && !Array.isArray(s))
  ) {
    return { error: 'JSON: Statement must be a list of statements (objects)' };
  }
  return { doc: raw as PolicyDoc };
}

const pretty = (d: PolicyDoc) => JSON.stringify(d, null, 2);

export function PolicyEditor({
  value,
  onChange,
  onValidityChange,
  catalog,
  disabled = false,
}: {
  value: PolicyDoc;
  onChange: (doc: PolicyDoc) => void;
  onValidityChange?: (valid: boolean) => void;
  catalog: string[];
  disabled?: boolean;
}) {
  const [text, setText] = useState(() => pretty(value));
  const [error, setError] = useState<string | null>(null);
  const known = useRef(JSON.stringify(value));

  useEffect(() => {
    const now = JSON.stringify(value);
    if (now !== known.current) {
      known.current = now;
      setText(pretty(value));
      setError(null);
    }
  }, [value]);

  const validityCb = useRef(onValidityChange);
  validityCb.current = onValidityChange;
  useEffect(() => {
    validityCb.current?.(error === null);
  }, [error]);

  const statements = Array.isArray(value.Statement) ? value.Statement : [];

  function emit(doc: PolicyDoc) {
    known.current = JSON.stringify(doc);
    setText(pretty(doc));
    setError(null);
    onChange(doc);
  }

  function setStatement(i: number, next: PolicyStatement) {
    emit({ ...value, Statement: statements.map((s, j) => (j === i ? next : s)) });
  }

  function setSelected(i: number, selected: Set<string>) {
    const stmt = statements[i];
    setStatement(i, { ...stmt, Action: rewriteActions(stmt, selected, catalog) });
  }

  function onJson(next: string) {
    setText(next);
    const { doc, error: err } = parseDoc(next);
    if (!doc) {
      setError(err ?? 'Invalid JSON');
      return;
    }
    setError(null);
    known.current = JSON.stringify(doc);
    onChange(doc);
  }

  const services = Array.from(new Set(catalog.map(serviceOf)));

  return (
    <Tabs defaultValue="form">
      <TabsList>
        <TabsTrigger value="form">Form</TabsTrigger>
        <TabsTrigger value="json">JSON</TabsTrigger>
      </TabsList>
      <TabsContent value="form" className="space-y-4">
        {error && (
          <p className="text-sm text-warning">
            JSON is broken — the Form shows the last valid version; fix the JSON to sync again.
          </p>
        )}
        {statements.map((stmt, i) => {
          const selected = selectedActions(stmt, catalog);
          const unknown = toList(stmt.Action).filter(
            (p) => !catalog.some((a) => patternMatches(p, a))
          );
          return (
            <fieldset key={i} className="space-y-3 rounded-md border border-input p-4">
              <div className="flex items-center gap-3">
                <legend className="sr-only">Statement {i + 1}</legend>
                <span className="text-sm font-medium">Statement {i + 1}</span>
                <NativeSelect
                  aria-label={`Statement ${i + 1} effect`}
                  value={stmt.Effect}
                  disabled={disabled}
                  onChange={(e) =>
                    setStatement(i, { ...stmt, Effect: e.target.value as 'Allow' | 'Deny' })
                  }
                >
                  <option value="Allow">Allow</option>
                  <option value="Deny">Deny</option>
                </NativeSelect>
                {!disabled && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    aria-label={`Delete statement ${i + 1}`}
                    onClick={() => emit({ ...value, Statement: statements.filter((_, j) => j !== i) })}
                  >
                    Delete
                  </Button>
                )}
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {services.map((svc) => {
                  const acts = catalog.filter((a) => serviceOf(a) === svc);
                  const all = acts.every((a) => selected.has(a));
                  return (
                    <div key={svc} className="space-y-1">
                      <label className="flex items-center gap-2 text-sm font-medium">
                        <input
                          type="checkbox"
                          aria-label={`Select all ${svc}`}
                          checked={all}
                          disabled={disabled}
                          onChange={(e) => {
                            const next = new Set(selected);
                            acts.forEach((a) => (e.target.checked ? next.add(a) : next.delete(a)));
                            setSelected(i, next);
                          }}
                        />
                        {svc}
                      </label>
                      {acts.map((a) => (
                        <label key={a} className="ml-6 flex items-center gap-2 text-sm">
                          <input
                            type="checkbox"
                            aria-label={a}
                            checked={selected.has(a)}
                            disabled={disabled}
                            onChange={(e) => {
                              const next = new Set(selected);
                              if (e.target.checked) next.add(a);
                              else next.delete(a);
                              setSelected(i, next);
                            }}
                          />
                          {a.slice(a.indexOf(':') + 1)}
                        </label>
                      ))}
                    </div>
                  );
                })}
              </div>
              {unknown.length > 0 && (
                <p className="text-xs text-muted-foreground">
                  Patterns outside the catalog (kept as is, edit in the JSON tab):{' '}
                  {unknown.map((u) => (
                    <Badge key={u} variant="outline" className="mr-1">
                      {u}
                    </Badge>
                  ))}
                </p>
              )}
            </fieldset>
          );
        })}
        {!disabled && (
          <Button
            type="button"
            variant="outline"
            onClick={() =>
              emit({
                ...value,
                Statement: [...statements, { Effect: 'Allow', Action: [], Resource: '*' }],
              })
            }
          >
            Add statement
          </Button>
        )}
      </TabsContent>
      <TabsContent value="json" className="space-y-2">
        <textarea
          aria-label="Policy JSON"
          value={text}
          readOnly={disabled}
          onChange={(e) => onJson(e.target.value)}
          spellCheck={false}
          rows={16}
          className="w-full rounded-md border border-input bg-background p-3 font-mono text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </TabsContent>
    </Tabs>
  );
}
