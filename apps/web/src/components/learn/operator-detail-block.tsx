'use client';

import dynamic from 'next/dynamic';
import Script from 'next/script';
import { useEffect, useRef } from 'react';
import {
  FASTEXPR_DARK_THEME,
  FASTEXPR_LANGUAGE_ID,
  registerFastExprLanguage,
} from '@/components/simulate/fastexpr-language';
import type { OperatorDetailBlock, SimulationSettings } from './operator-catalog';

const Editor = dynamic(() => import('@monaco-editor/react'), { ssr: false });

declare global {
  interface Window {
    MathJax?: { typesetPromise?: (elements?: HTMLElement[]) => Promise<void> };
  }
}

let mathJaxReady: Promise<void> | null = null;
function waitForMathJax(): Promise<void> {
  if (!mathJaxReady) {
    mathJaxReady = new Promise((resolve) => {
      const check = () => {
        if (window.MathJax?.typesetPromise) resolve();
        else setTimeout(check, 100);
      };
      check();
    });
  }
  return mathJaxReady;
}

function TextBlock({ html }: { html: string }) {
  return (
    <div className="learn__block">
      <div className="block-text" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  );
}

function TableBlock({ rows }: { rows: string[][] }) {
  return (
    <div className="learn__block">
      <div className="block-table-wrapper block-table-wrapper--legacy">
        <table cellSpacing={0} className="block-table">
          <tbody>
            {rows.map((row, i) => (
              <tr className="block-table__row" key={i}>
                {row.map((cell, j) => (
                  <td className="block-table__el" key={j}>
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ImageBlock({ url, alt, width, height }: { url: string; alt: string; width: number; height: number }) {
  return (
    <div className="learn__block">
      <div className="block-image">
        {/* eslint-disable-next-line @next/next/no-img-element -- ảnh ngoại vực (CDN của
            chính WorldQuant BRAIN), next/image không proxy được domain lạ mà không cấu hình. */}
        <img alt={alt} src={url} style={{ width: `${width}px`, aspectRatio: `${width} / ${height}` }} />
      </div>
    </div>
  );
}

function EquationBlock({ latex }: { latex: string }) {
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    let cancelled = false;
    waitForMathJax().then(() => {
      if (!cancelled && ref.current) {
        window.MathJax?.typesetPromise?.([ref.current]);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [latex]);

  return (
    <div className="learn__block">
      <Script
        id="mathjax-script"
        src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"
        strategy="afterInteractive"
      />
      <div className="block-equation">
        <span ref={ref} style={{ display: 'block' }}>
          {latex}
        </span>
      </div>
    </div>
  );
}

function titleCase(value: string): string {
  if (!value) return value;
  return value.charAt(0).toUpperCase() + value.slice(1).toLowerCase();
}

const LANGUAGE_LABELS: Record<string, string> = { FASTEXPR: 'Fast Expression' };

const SETTINGS_COLUMNS: Array<{
  label: string;
  align: 'left' | 'right';
  value: (s: SimulationSettings) => string | number;
}> = [
  { label: 'Region', align: 'left', value: (s) => s.region },
  { label: 'Universe', align: 'left', value: (s) => s.universe },
  { label: 'Language', align: 'left', value: (s) => LANGUAGE_LABELS[s.language] ?? s.language },
  { label: 'Decay', align: 'right', value: (s) => s.decay },
  { label: 'Delay', align: 'right', value: (s) => s.delay },
  { label: 'Truncation', align: 'right', value: (s) => s.truncation },
  { label: 'Neutralization', align: 'left', value: (s) => titleCase(s.neutralization) },
  { label: 'Pasteurization', align: 'left', value: (s) => titleCase(s.pasteurization) },
  { label: 'NaN Handling', align: 'left', value: (s) => titleCase(s.nanHandling) },
  { label: 'Unit Handling', align: 'left', value: (s) => titleCase(s.unitHandling) },
  { label: 'Max Trade', align: 'left', value: (s) => s.maxTrade },
  { label: 'Max Position', align: 'left', value: (s) => s.maxPosition ?? '' },
];

function SimulationExampleBlock({
  code,
  settings,
  containerId,
}: {
  code: string;
  settings: SimulationSettings;
  containerId: string;
}) {
  const lineCount = code.split(/\r\n|\r|\n/).length;
  return (
    <div className="learn__block">
      <div className="alpha_code" id={containerId}>
        <div className="code-sample-content" style={{ width: 760, height: lineCount * 20 }}>
          <Editor
            width={760}
            height={lineCount * 20}
            defaultLanguage={FASTEXPR_LANGUAGE_ID}
            beforeMount={registerFastExprLanguage}
            value={code}
            theme={FASTEXPR_DARK_THEME}
            options={{
              readOnly: true,
              domReadOnly: true,
              minimap: { enabled: false },
              lineNumbers: 'on',
              folding: false,
              scrollBeyondLastLine: false,
              automaticLayout: true,
              overviewRulerLanes: 0,
              fontFamily: 'Consolas, "Courier New", monospace',
              fontSize: 14,
              scrollbar: { vertical: 'hidden', horizontal: 'hidden' },
            }}
          />
        </div>
        <div className="alpha_code__actions">
          <div className="alpha_code">
            <button className="ui button alpha_code__clone-alpha-btn" type="button">
              <span>Open example alpha in Simulate</span>
            </button>
          </div>
        </div>
        <div className="alpha_code__table">
          <h6 className="alpha_code__table-title">
            <span>Simulation Settings</span>
          </h6>
          <div className="alpha_code__table--data">
            <table className="ui small table summary-table">
              <thead>
                <tr className="summary-table-head">
                  {SETTINGS_COLUMNS.map((col) => (
                    <th className={`summary-table-cell-${col.align}`} key={col.label}>
                      <span>{col.label}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr className="summary-table-body">
                  {SETTINGS_COLUMNS.map((col) => (
                    <td className={`summary-table-cell-${col.align}`} key={col.label}>
                      {col.value(settings)}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}

export function OperatorDetailBlockView({ block, blockKey }: { block: OperatorDetailBlock; blockKey: string }) {
  switch (block.type) {
    case 'text':
      return <TextBlock html={block.html} />;
    case 'table':
      return <TableBlock rows={block.rows} />;
    case 'image':
      return <ImageBlock url={block.url} alt={block.alt} width={block.width} height={block.height} />;
    case 'equation':
      return <EquationBlock latex={block.latex} />;
    case 'simulation_example':
      return (
        <SimulationExampleBlock
          code={block.code}
          settings={block.settings}
          containerId={`alpha-code-container-${blockKey}`}
        />
      );
    default:
      return null;
  }
}
