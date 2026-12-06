'use client';

import { Suspense, useState, useRef, useEffect, Fragment, type ReactNode } from 'react';
import dynamic from 'next/dynamic';
import { useRouter, useSearchParams } from 'next/navigation';
import { DragDropContext, Droppable, Draggable, type DropResult } from '@hello-pangea/dnd';
import {
  Loader2,
  Settings,
  LineChart,
  BarChart2,
  Pencil,
} from 'lucide-react';
import { useCurrentUser } from '@/lib/use-current-user';
import { toast } from 'sonner';
import {
  useCreateAlpha,
  useCreateSimulation,
  useSimulationStatus,
  useSimulationResult,
  useTriggerSelfCorrelation,
  SELF_CORRELATION_POLL_TIMEOUT_TICKS,
  useCancelSimulation,
  type SimulationSettings,
} from '@/lib/api/queries/simulations';
import { useSubmitAlpha } from '@/lib/api/queries/submission';
import { ApiError } from '@/lib/api/errors';
import {
  SettingsModal,
  docSettingsDaLuu,
} from '@/components/simulate/settings-modal';
import { DEFAULT_UNIVERSE } from '@/lib/universes';
import { ResultPanel, type ResultPanelStatus } from '@/components/simulate/result-panel';
import { useDomDropdown } from '@/components/simulate/use-dom-dropdown';
import { LearnContent } from '@/components/learn/learn-content';
import { DataExplorerContent } from '@/components/data/data-explorer-content';
import {
  registerFastExprLanguage,
  FASTEXPR_LANGUAGE_ID,
  FASTEXPR_DARK_THEME,
  FASTEXPR_LIGHT_THEME,
} from '@/components/simulate/fastexpr-language';
import { fitnessRatingIconSuffix, formatFitnessRating, formatMetric } from '@/components/data/format';
import { TooltipWbs } from '@/components/data/tooltip-wbs';
import { format as formatDateTime } from 'date-fns';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';

const Editor = dynamic(() => import('@monaco-editor/react'), {
  ssr: false,
  loading: () => (
    <div className="h-full w-full flex items-center justify-center text-xs" style={{ backgroundColor: BG_MID, color: '#666' }}>
      Loading editor...
    </div>
  ),
});

const ACCENT = '#2991d1';
const BG = '#222733';
const BG_DARK = '#2f3545';
const BG_MID = '#353e4f';
const BG_LIGHT = '#f7f9fb';
const BORDER = '#58677a';
const BORDER_LIGHT = '#d5dae4';
const TEXT_PRIMARY = '#f7f9fb';
const TEXT_SECONDARY = '#c4d2dd';
const TEXT_MUTED = '#7b8292';
const TEXT_DARK = '#353e4f';
const BTN_GREEN = '#47b74a';
const BTN_GRAY = '#7b8292';

const DEFAULT_CODE = '';

export type SimulationData = {
  id: string;
  name: string;
  status: string;
  date: string;
  code: string;
  universe: string;
  backendSimulationId?: number | null;
  error?: string | null;
  dangKhoiChay?: boolean;
  currentAlphaId?: string | null;
  coCanhBaoDonVi?: boolean;
  settings?: SimulationSettings;
};

export function taoSimulationMacDinh(initialAlphaId: string | null = null): SimulationData {
  return {
    id: 'sim-1',
    name: 'Simulation 1',
    status: 'pending',
    date: '2024-01-15',
    code: DEFAULT_CODE,
    universe: DEFAULT_UNIVERSE,
    backendSimulationId: null,
    error: null,
    dangKhoiChay: false,
    currentAlphaId: initialAlphaId,
  };
}

const KHOA_LUU_TRU_TABS = 'alpha.simulate.tabs';

const TAB_STALE_MS = 30 * 60 * 1000;

type TabDaLuu = Omit<SimulationData, 'dangKhoiChay' | 'error'>;

const CUSTOMIZE_MENU_ITEMS: Record<string, string> = {
  chart: 'Chart',
  summary: 'Summary',
  correlation: 'Correlation',
  testingStatus: 'Testing Status',
  performanceComparison: 'Performance Comparison',
  properties: 'Properties',
};
const CUSTOMIZE_MENU_DEFAULT_ORDER = Object.keys(CUSTOMIZE_MENU_ITEMS);
const KHOA_LUU_TRU_CUSTOMIZE_ORDER = 'alpha.simulate.customizeMenuOrder';

function docCustomizeMenuOrder(): string[] {
  try {
    const raw = window.localStorage.getItem(KHOA_LUU_TRU_CUSTOMIZE_ORDER);
    if (!raw) return CUSTOMIZE_MENU_DEFAULT_ORDER;
    const parsed = JSON.parse(raw);
    const validSet = new Set(CUSTOMIZE_MENU_DEFAULT_ORDER);
    if (
      !Array.isArray(parsed) ||
      parsed.length !== CUSTOMIZE_MENU_DEFAULT_ORDER.length ||
      !parsed.every((k) => validSet.has(k))
    ) {
      return CUSTOMIZE_MENU_DEFAULT_ORDER;
    }
    return parsed as string[];
  } catch {
    return CUSTOMIZE_MENU_DEFAULT_ORDER;
  }
}

function ghiCustomizeMenuOrder(order: string[]) {
  try {
    window.localStorage.setItem(KHOA_LUU_TRU_CUSTOMIZE_ORDER, JSON.stringify(order));
  } catch {
  }
}

function docTabsDaLuu(): { simulationId: string; simulations: TabDaLuu[] } | null {
  try {
    const raw = window.sessionStorage.getItem(KHOA_LUU_TRU_TABS);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { simulationId?: string; simulations?: TabDaLuu[]; savedAt?: number };
    if (!Array.isArray(parsed.simulations) || parsed.simulations.length === 0 || !parsed.simulationId) {
      return null;
    }
    if (typeof parsed.savedAt !== 'number' || Date.now() - parsed.savedAt > TAB_STALE_MS) {
      window.sessionStorage.removeItem(KHOA_LUU_TRU_TABS);
      return null;
    }
    return { simulationId: parsed.simulationId, simulations: parsed.simulations };
  } catch {
    return null;
  }
}

function ghiTabsDaLuu(simulationId: string, simulations: SimulationData[]) {
  try {
    const toSave: TabDaLuu[] = simulations.map(({ dangKhoiChay: _bo1, error: _bo2, ...rest }) => rest);
    window.sessionStorage.setItem(
      KHOA_LUU_TRU_TABS,
      JSON.stringify({ simulationId, simulations: toSave, savedAt: Date.now() }),
    );
  } catch {
  }
}

function PanelResizeHandler({ onResize, onResizeEnd, isResizing }: { onResize: (absoluteX: number) => void; onResizeEnd: () => void; isResizing: boolean }) {
  const handleMouseDown = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    
    const handleMouseMove = (moveEvent: MouseEvent) => {
      onResize(moveEvent.clientX);
    };

    const handleMouseUp = () => {
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
      document.body.style.userSelect = '';
      document.body.style.cursor = '';
      onResizeEnd();
    };

    document.addEventListener('mousemove', handleMouseMove);
    document.addEventListener('mouseup', handleMouseUp);
    document.body.style.userSelect = 'none';
    document.body.style.cursor = 'col-resize';
  };

  return (
    <div
      onMouseDown={handleMouseDown}
      className="SplitPaneResizer"
      style={{
        borderLeft: '5px solid rgba(255, 255, 255, 0)',
        borderRight: '5px solid rgba(255, 255, 255, 0)',
        margin: '0px -5px',
        cursor: 'col-resize',
        order: 2,
        backgroundColor: isResizing ? ACCENT : undefined,
      }}
    />
  );
}

const IS_GATE_HELP_LINKS: Record<string, { href: string; title: string }> = {
  Sharpe: {
    href: 'https://support.worldquantbrain.com/hc/en-us/articles/20251383456663',
    title: 'How to improve Sharpe?',
  },
  Fitness: {
    href: 'https://support.worldquantbrain.com/hc/en-us/articles/20251386376471',
    title: 'How to increase fitness of alphas',
  },
  'Sub-universe Sharpe': {
    href: 'https://support.worldquantbrain.com/hc/en-us/articles/6568644868375',
    title: 'How do I resolve this error: "Sub-universe Sharpe NaN is not above cutoff…"?',
  },
};

const TESTING_STATUS_KEYS = ['PASS', 'FAIL', 'WARNING', 'ERROR', 'PENDING'] as const;
type TestingStatusKey = (typeof TESTING_STATUS_KEYS)[number];

const createInitialTestingStatusOpen = (): Record<TestingStatusKey, boolean> =>
  Object.fromEntries(TESTING_STATUS_KEYS.map((k) => [k, false])) as Record<TestingStatusKey, boolean>;

function formatCheckMessage(message: string, name: string, status: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const numberRe = /-?\d+(?:\.\d+)?%?/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = numberRe.exec(message)) !== null) {
    if (match.index > lastIndex) {
      parts.push(message.slice(lastIndex, match.index));
    }
    const raw = match[0];
    const hasPercent = raw.endsWith('%');
    const num = parseFloat(hasPercent ? raw.slice(0, -1) : raw);
    parts.push(
      <strong key={`n${key++}`}>{Number.isFinite(num) ? num.toFixed(2) : raw}{hasPercent ? '%' : ''}</strong>
    );
    lastIndex = match.index + raw.length;
  }
  if (lastIndex < message.length) {
    parts.push(message.slice(lastIndex));
  }

  const link = status === 'FAIL' ? IS_GATE_HELP_LINKS[name] : undefined;
  if (link && typeof parts[0] === 'string' && parts[0].startsWith(name)) {
    const rest = parts[0].slice(name.length);
    parts[0] = (
      <Fragment key="link-wrap">
        <a href={link.href} target="_blank" rel="noreferrer" title={link.title}>
          {name}
        </a>
        {rest}
      </Fragment>
    );
  }

  return parts;
}

const ALPHA_EXAMPLES: string[] = [
  `/*
 HYPOTHESIS: Companies that generate high operating cash flow compared to their long-term debt may service debt more comfortably and do well in the future.

 IMPLEMENTATION: Rank the ratio of cash flow from operations (CFO) to long-term debt using fundamental data.

 HINT TO IMPROVE THE ALPHA: Can performing a time series comparison of the ratio of CFO to long-term debt, highlight increasing financial health overtime and produce better signal?
*/

rank(cfo / long_term_debt)`,
  `/*
 HYPOTHESIS: Stocks trading at lower price-to-earnings multiples relative to the cross section may be undervalued value opportunities.

 IMPLEMENTATION: Rank stocks inversely by their price-to-earnings ratio (pe_ratio) using valuation data.

 HINT TO IMPROVE THE ALPHA: Can neutralizing by sector or industry help avoid value traps in declining sectors?
*/

-rank(pe_ratio)`,
  `/*
 HYPOTHESIS: Stocks with higher operating income compared to CapEx can be a sign of the company not investing much in growth and the stock may not grow as much, thus we should sell those stocks.

 IMPLEMENTATION: Utilize fundamental data fields like CapEx (capital expenditure) and operating income (a proxy for EBIT). CapEx is money spent on acquiring/maintaining fixed assets. Compare CapEx with operating income, and short stocks with inadequate CapEx relative to operating income.

 HINT TO IMPROVE THE ALPHA: Can different neutralization settings improve the alpha performance?
*/

-rank(operating_income / capex)`,
  `/*
 HYPOTHESIS: Companies that invest comparatively more in R&D relative to their industry peers, while also maintaining high gross margin, are likely companies that have invested for growth and have more room for growth in the future.

 IMPLEMENTATION: Using fundamental data, rank R&D intensity within each industry group, because different industries may have very different typical R&D spend. Boost the alpha signal for companies whose gross margin also ranks above the industry median.

 HINT TO IMPROVE THE ALPHA: Can the alpha work well if comparing among companies that are already more sizeable (TOP500), because smaller companies may consider high R&D spend as too risky given lower cashflows?
*/

alpha = group_rank(rd_intensity, industry);

group_rank(gross_margin, industry) > 0.5 ? alpha * 2 : alpha`,
  `/*
 HYPOTHESIS: It is usually safer to go long on companies that can easily pay back the short term debt using high liquid assets.

 IMPLEMENTATION: Zscore of the ratio between cash equivalents and short term debt is calculated with higher readings refer to higher ratio when compared with the market using fundamental data.

 HINT TO IMPROVE THE ALPHA: Try comparing a stock with its peers instead of the whole market.
*/

zscore(cash_equivalents / short_term_debt)`,
  `/*
 HYPOTHESIS: Stocks with strong earnings momentum and positive surprises tend to drift upwards following results (post-earnings-announcement drift).

 IMPLEMENTATION: Long stocks with higher standardized unexpected earnings using fundamental announcement data.

 HINT TO IMPROVE THE ALPHA: Can combining this with price momentum (returns) confirm the post-earnings drift?
*/

rank(standardized_unexpected_earnings)`,
  `/*
 HYPOTHESIS: If the operating income of a company is currently higher than its past 1 year history, buy the company's stock and vice-versa.

 IMPLEMENTATION: Using ts_rank to identify current performance of the company compared to its own history, using the fundamental data field "operating_income".

 HINT TO IMPROVE THE ALPHA: Rather than comparing the value directly, can calculating a ratio that includes stock market moves, improve the signal?
*/

ts_rank(operating_income,252)`,
  `/*
 HYPOTHESIS: A recent increase in a company's total liabilities relative to its own history may indicate rising leverage or borrowing needs. This may deteriorate the company's financial health, potentially leading to lower profitability or financial distress.

 IMPLEMENTATION: Using ts_rank() operator, sell stocks when there is an increase in total liabilities within a year using fundamental data.

 HINT TO IMPROVE THE ALPHA: Could observing the increase over a shorter period improve accuracy?
*/

-ts_rank(total_liabilities,252)`,
  `/*
 HYPOTHESIS: Comparatively higher liabilities may indicate that the company has higher leverage and may have higher returns in the future.

 IMPLEMENTATION: Compare liabilities among companies using the fundamental data field "total_liabilities".

 HINT TO IMPROVE THE ALPHA: Different companies have different scale of assets. Can performing a ratio analysis comparison by normalizing the liability with company assets improve Alpha performance?
*/

total_liabilities`,
];

export default function SimulatePage() {
  return (
    <Suspense fallback={<SimulateSkeleton />}>
      <SimulatePageInner />
    </Suspense>
  );
}

function SimulateSkeleton() {
  return (
    <div className="h-screen flex items-center justify-center" style={{ backgroundColor: BG, color: TEXT_SECONDARY }}>
      <div className="h-5 w-5 border-2 border-t-transparent rounded-full animate-spin" style={{ borderColor: TEXT_SECONDARY, borderTopColor: 'transparent' }} />
      <span className="ml-2">Loading...</span>
    </div>
  );
}

function ConfirmChangeCodeModal({
  open,
  onOpenChange,
  title,
  warningText,
  primaryLabel,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  warningText: string;
  primaryLabel: string;
  onConfirm: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <div className="modal__content--closeTab">
          <header className="modal__header">
            <DialogTitle asChild>
              <h3 className="modal__title">{title}</h3>
            </DialogTitle>
          </header>
          <DialogDescription asChild>
            <div className="editor-close-tab__modal--content">
              <div>The code in this tab has not been simulated yet or has been modified since it was last simulated.</div>
              <div className="editor-close-tab__modal--section--text">{warningText}</div>
            </div>
          </DialogDescription>
          <div className="editor-close-tab__modal-section--buttons">
            <button type="button" className="button button--md button--secondary" onClick={() => onOpenChange(false)}>
              Cancel
            </button>
            <button type="button" className="button button--md button--primary" onClick={onConfirm}>
              {primaryLabel}
            </button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function SimulatePageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialAlphaId = searchParams?.get('alpha') ?? null;
  const { isLoading: authLoading } = useCurrentUser();

  const [alphaName, setAlphaName] = useState('');
  const ddChartRange = useDomDropdown<HTMLDivElement>();
  const ddTabList = useDomDropdown<HTMLDivElement>();
  const [chartRangeLabel, setChartRangeLabel] = useState<'PnL' | 'Sharpe' | 'Turnover'>('PnL');

  const [startDate, setStartDate] = useState('2020-01-01');
  const [endDate, setEndDate] = useState('2024-12-31');

  const [tabsDaLuu] = useState(() => docTabsDaLuu());
  const [simulationId, setSimulationId] = useState<string | null>(tabsDaLuu?.simulationId ?? 'sim-1');
  type TabId = 'code' | 'results' | 'learn' | 'data';
  const [leftTab, setLeftTab] = useState<TabId>('code');
  const [rightTab, setRightTab] = useState<TabId | null>('results');
  const openTabs: TabId[] = rightTab ? [leftTab, rightTab] : [leftTab];
  const toggleTab = (tab: TabId) => {
    if (tab === leftTab) {
      if (rightTab) {
        setLeftTab(rightTab);
        setRightTab(null);
      }
      return;
    }
    if (tab === rightTab) {
      setRightTab(null);
      return;
    }
    if (tab === 'code') {
      setRightTab(leftTab);
      setLeftTab('code');
      return;
    }
    setRightTab(tab);
  };
  const showCode = leftTab === 'code';
  const showResults = leftTab === 'results' || rightTab === 'results';
  const [resultTab, setResultTab] = useState<'pnl' | 'summary' | 'correlation' | 'testingStatus' | 'properties' | 'settings'>('pnl');
  const [leftPanelWidthPercent, setLeftPanelWidthPercent] = useState(60);
  const [isResizing, setIsResizing] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const chartBlockRef = useRef<HTMLDivElement>(null);
  const summaryBlockRef = useRef<HTMLDivElement>(null);
  const correlationBlockRef = useRef<HTMLDivElement>(null);
  const testingStatusBlockRef = useRef<HTMLDivElement>(null);
  const [correlationOpen, setCorrelationOpen] = useState(false);
  const [selfCorrPollId, setSelfCorrPollId] = useState<string | null>(null);
  const [selfCorrCommitInFlight, setSelfCorrCommitInFlight] = useState<boolean | null>(null);
  const [selfCorrErrorMsg, setSelfCorrErrorMsg] = useState<string | null>(null);
  const selfCorrTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    return () => {
      if (selfCorrTimeoutRef.current) clearTimeout(selfCorrTimeoutRef.current);
    };
  }, []);
  const triggerSelfCorrelation = useTriggerSelfCorrelation();
  const submitAlphaMutation = useSubmitAlpha();
  const [submitAfterSelfCorrCheck, setSubmitAfterSelfCorrCheck] = useState(false);
  const selfCorrStaleRetryCountRef = useRef(0);
  const [submitSuccessMsg, setSubmitSuccessMsg] = useState(false);
  const [submitFailMsg, setSubmitFailMsg] = useState(false);
  const [summaryMetricsOpen, setSummaryMetricsOpen] = useState(true);
  const [testingStatusOpen, setTestingStatusOpen] = useState<Record<TestingStatusKey, boolean>>(
    createInitialTestingStatusOpen
  );
  const propertiesBlockRef = useRef<HTMLDivElement>(null);
  const customizeBlockRef = useRef<HTMLDivElement>(null);
  const [customizeMenuOpen, setCustomizeMenuOpen] = useState(false);
  const [customizeMenuOrder, setCustomizeMenuOrder] = useState<string[]>(() => docCustomizeMenuOrder());
  useEffect(() => {
    ghiCustomizeMenuOrder(customizeMenuOrder);
  }, [customizeMenuOrder]);
  const handleCustomizeMenuDragEnd = (result: DropResult) => {
    if (!result.destination) return;
    setCustomizeMenuOrder((prev) => {
      const next = Array.from(prev);
      const [moved] = next.splice(result.source.index, 1);
      next.splice(result.destination!.index, 0, moved);
      return next;
    });
  };
  const scrollToBlock = (ref: React.RefObject<HTMLDivElement>, tab: typeof resultTab) => {
    setResultTab(tab);
    setCustomizeMenuOpen(false);
    ref.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  };
  const [simulations, setSimulations] = useState<SimulationData[]>(() =>
    tabsDaLuu
      ? tabsDaLuu.simulations.map((t) => ({ ...t, dangKhoiChay: false, error: null }))
      : [taoSimulationMacDinh(initialAlphaId)]
  );

  useEffect(() => {
    if (!simulationId) return;
    ghiTabsDaLuu(simulationId, simulations);
  }, [simulationId, simulations]);

  const [macDinhSettings] = useState<SimulationSettings>(() => docSettingsDaLuu());
  const currentSim = simulations.find(s => s.id === simulationId) || simulations[0];
  const settings: SimulationSettings = currentSim?.settings ?? macDinhSettings;
  const isShowTestPeriodDisabled = Number(settings.test_period_years ?? 0) === 0;
  const [showTestPeriod, setShowTestPeriod] = useState(false);
  const revealed = isShowTestPeriodDisabled || showTestPeriod;
  const [summaryPeriod, setSummaryPeriod] = useState<'TRAIN' | 'TEST' | 'IS'>(() =>
    isShowTestPeriodDisabled ? 'IS' : 'TRAIN'
  );
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  useEffect(() => {
    setShowTestPeriod(false);
    setSummaryPeriod(Number(settings.test_period_years ?? 0) === 0 ? 'IS' : 'TRAIN');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [simulationId]);
  const [editorTheme, setEditorTheme] = useState<'vs-dark' | 'light'>('vs-dark');

  const createAlphaMutation = useCreateAlpha();
  const createSimulationMutation = useCreateSimulation();
  const cancelSimulationMutation = useCancelSimulation();

  const activeBackendSimId = currentSim?.backendSimulationId ?? null;
  const simError = currentSim?.error ?? null;
  const dangKhoiChay = currentSim?.dangKhoiChay ?? false;

  const dangGuiYeuCau = dangKhoiChay;

  useEffect(() => {
    setTestingStatusOpen(createInitialTestingStatusOpen());
  }, [activeBackendSimId]);

  const statusQuery = useSimulationStatus(activeBackendSimId);
  const isCompleted = statusQuery.data?.status === 'completed';
  const resultQuery = useSimulationResult(activeBackendSimId, isCompleted, selfCorrPollId);

  let trangThai: ResultPanelStatus = 'rong';
  let tienDo = 0;
  let loiMessage: string | null = null;
  let ketQua = resultQuery.data ?? null;

  if (simError) {
    trangThai = 'loi';
    loiMessage = simError;
  } else if (activeBackendSimId === null && !dangGuiYeuCau) {
    trangThai = 'rong';
  } else if (statusQuery.isError) {
    trangThai = 'loi';
    loiMessage = (statusQuery.error as Error)?.message || 'Failed to fetch simulation status';
  } else if (statusQuery.data) {
    const s = statusQuery.data.status;
    if (s === 'pending' || s === 'running') {
      trangThai = 'dang-chay';
      tienDo = statusQuery.data.progress ?? 0;
    } else if (s === 'completed') {
      if (resultQuery.isError) {
        trangThai = 'loi';
        loiMessage = (resultQuery.error as Error)?.message || 'Failed to fetch simulation result';
      } else {
        trangThai = 'xong';
        tienDo = 100;
        ketQua = resultQuery.data ?? null;
      }
    } else if (s === 'failed') {
      trangThai = 'loi';
      loiMessage = statusQuery.data.error_message || 'Simulation failed';
    } else if (s === 'cancelled') {
      trangThai = 'rong';
    } else {
      trangThai = 'dang-chay';
      tienDo = statusQuery.data.progress ?? 0;
    }
  } else {
    trangThai = 'dang-chay';
    tienDo = 0;
  }

  useEffect(() => {
    if (selfCorrPollId && ketQua?.self_correlation_request_id === selfCorrPollId) {
      if (selfCorrTimeoutRef.current) {
        clearTimeout(selfCorrTimeoutRef.current);
        selfCorrTimeoutRef.current = null;
      }
      setSelfCorrPollId(null);
      setSelfCorrCommitInFlight((prev) => (prev === true ? false : prev));
      setSelfCorrErrorMsg(ketQua?.self_correlation_error ?? null);
    }
  }, [selfCorrPollId, ketQua?.self_correlation_request_id, ketQua?.self_correlation_error]);

  function guiSelfCorrelation(commit: boolean) {
    if (!activeBackendSimId || triggerSelfCorrelation.isPending || selfCorrPollId) return;
    setSelfCorrErrorMsg(null);
    if (commit) setSelfCorrCommitInFlight(true);
    triggerSelfCorrelation.mutate(
      { simulationId: activeBackendSimId, commit },
      {
        onSuccess: (data) => {
          setSelfCorrPollId(data.request_id);
          if (selfCorrTimeoutRef.current) clearTimeout(selfCorrTimeoutRef.current);
          selfCorrTimeoutRef.current = setTimeout(() => {
            setSelfCorrPollId((curr) => (curr === data.request_id ? null : curr));
            setSelfCorrCommitInFlight((prev) => (prev === true ? false : prev));
            setSelfCorrErrorMsg('Timed out waiting for self-correlation result.');
          }, SELF_CORRELATION_POLL_TIMEOUT_TICKS * 1000);
        },
      },
    );
  }

  function doSubmitAlpha() {
    const alphaId = currentSim?.currentAlphaId;
    if (!alphaId || submitAlphaMutation.isPending) return;
    submitAlphaMutation.mutate(Number(alphaId), {
      onSuccess: () => setSubmitSuccessMsg(true),
      onError: (err: unknown) => {
        const isStale =
          (err instanceof ApiError && err.code === 'self_correlation_stale') ||
          (typeof err === 'object' &&
            err !== null &&
            ((err as { code?: string }).code === 'self_correlation_stale' ||
              (typeof (err as { detail?: unknown }).detail === 'object' &&
                (err as { detail: { error?: string } }).detail?.error === 'self_correlation_stale')));
        if (isStale && selfCorrStaleRetryCountRef.current < 1) {
          selfCorrStaleRetryCountRef.current += 1;
          setSubmitAfterSelfCorrCheck(true);
          guiSelfCorrelation(true);
          return;
        }
        const msg =
          err instanceof ApiError
            ? err.detail
            : err instanceof Error
              ? err.message
              : typeof err === 'object' && err && 'detail' in err && typeof (err as { detail: unknown }).detail === 'string'
                ? String((err as { detail: string }).detail)
                : typeof err === 'object' && err && 'detail' in err && typeof (err as { detail: unknown }).detail === 'object' && (err as { detail: { message?: string } }).detail?.message
                  ? String((err as { detail: { message: string } }).detail.message)
                  : 'Submit alpha failed';
        toast.error(msg);
      },
    });
  }

  useEffect(() => {
    if (submitAfterSelfCorrCheck && !selfCorrPollId && selfCorrCommitInFlight === false) {
      setSubmitAfterSelfCorrCheck(false);
      if (!selfCorrErrorMsg && ketQua?.is_gate_pass === true) {
        doSubmitAlpha();
      } else if (!selfCorrErrorMsg) {
        setSubmitFailMsg(true);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [submitAfterSelfCorrCheck, selfCorrPollId, selfCorrCommitInFlight, selfCorrErrorMsg, ketQua?.is_gate_pass]);

  const updateCurrentSim = (updates: Partial<SimulationData>) => {
    setSimulations(prev =>
      prev.map(s => (s.id === simulationId ? { ...s, ...updates } : s))
    );
  };

  const canhBaoDonVi = (((ketQua as { unit_warnings?: Array<{ message?: unknown }> } | null)?.unit_warnings) ?? [])
    .map((w) => String(w?.message ?? ''))
    .filter((m) => m !== '');
  const [thanhCamDaDongCho, setThanhCamDaDongCho] = useState<number | null>(null);
  const hienThanhCam = isCompleted && canhBaoDonVi.length > 0 && thanhCamDaDongCho !== activeBackendSimId;
  useEffect(() => {
    if (!isCompleted || !ketQua) return;
    const co = canhBaoDonVi.length > 0;
    if ((currentSim?.coCanhBaoDonVi ?? false) !== co) updateCurrentSim({ coCanhBaoDonVi: co });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isCompleted, ketQua, canhBaoDonVi.length]);

  const handleSimulate = async () => {
    const code = currentSim?.code?.trim();
    if (!code) return;
    if (currentSim?.dangKhoiChay) return;

    updateCurrentSim({ dangKhoiChay: true, error: null });
    setSubmitSuccessMsg(false);
    setSubmitFailMsg(false);
    setShowTestPeriod(false);
    setSummaryPeriod(isShowTestPeriodDisabled ? 'IS' : 'TRAIN');

    try {
      const res = await createAlphaMutation.mutateAsync({
        name: alphaName || 'anonymous',
        raw_code: code,
        settings,
      });
      const alphaId = res.id;
      updateCurrentSim({ currentAlphaId: String(alphaId) });

      const run = await createSimulationMutation.mutateAsync({
        alpha_id: alphaId,
        start_date: startDate,
        end_date: endDate,
        settings,
      });

      if (run.alpha_id) {
        updateCurrentSim({ currentAlphaId: String(run.alpha_id) });
      }

      updateCurrentSim({ backendSimulationId: run.id, error: null, coCanhBaoDonVi: false });
    } catch (err: unknown) {
      let errorMsg = 'Simulation failed';
      if (err && typeof err === 'object') {
        const anyErr = err as Record<string, unknown>;
        const detail = anyErr.detail;
        if (detail && typeof detail === 'object' && 'diagnostics' in (detail as Record<string, unknown>)) {
          const diags = (detail as { diagnostics: unknown }).diagnostics;
          errorMsg = Array.isArray(diags)
            ? diags.map((d: any) => (d && typeof d === 'object' && 'message' in d ? String(d.message) : JSON.stringify(d))).join('\n')
            : JSON.stringify(diags);
        } else if (typeof detail === 'string') {
          errorMsg = detail;
        } else if (anyErr.message && typeof anyErr.message === 'string') {
          errorMsg = anyErr.message;
        }
      }
      updateCurrentSim({ error: errorMsg });
    } finally {
      updateCurrentSim({ dangKhoiChay: false });
    }
  };

  const handleCancelSimulation = () => {
    if (activeBackendSimId) {
      cancelSimulationMutation.mutate(activeBackendSimId);
    }
  };

  const handleAddSimulation = () => {
    const macDinh = docSettingsDaLuu();
    const maxNum = simulations.reduce((max, s) => {
      const match = s.name.match(/Simulation (\d+)/);
      return match ? Math.max(max, parseInt(match[1])) : max;
    }, 0);
    const newSim: SimulationData = {
      id: `sim-${Date.now()}`,
      name: `Simulation ${maxNum + 1}`,
      status: 'pending',
      date: new Date().toISOString().split('T')[0],
      code: DEFAULT_CODE,
      universe: macDinh.universe || DEFAULT_UNIVERSE,
      backendSimulationId: null,
      error: null,
      dangKhoiChay: false,
      currentAlphaId: null,
      settings: macDinh,
    };
    setSimulations(prev => [...prev, newSim]);
    setSimulationId(newSim.id);
  };

  const doDeleteSimulation = (simId: string) => {
    const newSims = simulations.filter(s => s.id !== simId);
    setSimulations(newSims);
    if (simulationId === simId && newSims.length > 0) {
      setSimulationId(newSims[0].id);
    }
  };

  const [pendingCloseTabId, setPendingCloseTabId] = useState<string | null>(null);
  const [pendingExampleChange, setPendingExampleChange] = useState(false);

  const handleDeleteSimulation = (simId: string) => {
    const sim = simulations.find((s) => s.id === simId);
    if (sim && !sim.backendSimulationId && sim.code?.trim()) {
      setPendingCloseTabId(simId);
      return;
    }
    doDeleteSimulation(simId);
  };

  const handleCloneSimulation = () => {
    if (!currentSim) return;
    const maxNum = simulations.reduce((max, s) => {
      const match = s.name.match(/Simulation (\d+)/);
      return match ? Math.max(max, parseInt(match[1])) : max;
    }, 0);
    const newSim: SimulationData = {
      id: `sim-${Date.now()}`,
      name: `Simulation ${maxNum + 1}`,
      status: 'pending',
      date: new Date().toISOString().split('T')[0],
      code: currentSim.code,
      universe: currentSim.universe,
      backendSimulationId: null,
      error: null,
      dangKhoiChay: false,
      currentAlphaId: null,
      settings: { ...settings },
    };
    setSimulations(prev => [...prev, newSim]);
    setSimulationId(newSim.id);
    toast.success('Simulation cloned');
  };

  const handleResize = (absoluteX: number) => {
    const container = containerRef.current;
    if (!container) return;
    const containerRect = container.getBoundingClientRect();
    const newPercent = ((absoluteX - containerRect.left) / containerRect.width) * 100;
    const minPercent = 20;
    const maxPercent = 80;
    const clampedPercent = Math.min(Math.max(newPercent, minPercent), maxPercent);
    setLeftPanelWidthPercent(clampedPercent);
    setIsResizing(true);
  };

  const handleResizeEnd = () => {
    setIsResizing(false);
  };

  if (authLoading) {
    return (
      <div className="h-screen flex items-center justify-center" style={{ backgroundColor: BG }}>
        <Loader2 className="h-6 w-6 animate-spin" style={{ color: ACCENT }} />
      </div>
    );
  }

  const isCodeEmpty = !currentSim?.code || currentSim.code.trim() === '';
  const isSimulating = trangThai === 'dang-chay' || dangGuiYeuCau;
  const isSimulateDisabled = isSimulating || isCodeEmpty;

  const hasResult = trangThai === 'xong' && !!resultQuery.data;
  const hasISGateFail = ketQua?.is_gate?.some((c) => c.name !== 'Self-correlation' && c.status === 'FAIL') ?? false;
  const selfCorrBusy = triggerSelfCorrelation.isPending || !!selfCorrPollId;
  const isCheckDisabled = !hasResult || hasISGateFail || selfCorrBusy;
  const isSubmitDisabled =
    !hasResult || ketQua?.is_gate_pass !== true || submitAlphaMutation.isPending || submitAfterSelfCorrCheck || selfCorrBusy ||
    !revealed;

  function handleSubmitAlpha() {
    if (isSubmitDisabled) return;
    setSubmitFailMsg(false);
    selfCorrStaleRetryCountRef.current = 0;
    const selfCorrChecked = ketQua?.is_gate?.find((c) => c.name === 'Self-correlation')?.status !== 'PENDING';
    if (!selfCorrChecked) {
      setSubmitAfterSelfCorrCheck(true);
      guiSelfCorrelation(true);
      return;
    }
    doSubmitAlpha();
  }

  const resolvedUniverse = settings.universe || DEFAULT_UNIVERSE;
  const breadcrumbText = resolvedUniverse.includes('/')
    ? resolvedUniverse
    : `USA/d${settings.delay ?? 1}/${resolvedUniverse}`;

  const resultsPanel = showResults ? (
                <div className="editor-simulation" style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
                  <div className="editor-simulation__bay" style={{ position: 'relative', flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
                    <div className="simulation">
                    <div className="alphas-details-sections__content" id="alphas-details-sections__content">
                    <div className="alphas-details__data alphas-details__data--full-h" style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
                      {(hasResult || isSimulating) && (
                        <div className="alphas-details__actions" style={{ width: 42, flexShrink: 0, display: 'flex', flexDirection: 'column' }}>
                          <div className="alphas-details__actions-list" style={{ display: 'flex', flexDirection: 'column' }}>
                            <button
                              type="button"
                              onClick={() => scrollToBlock(chartBlockRef, 'pnl')}
                              className={`alphas-details__actions-item alphas-details__actions-item--chart ${resultTab === 'pnl' ? 'alphas-details__actions-item--active' : ''}`}
                              title="Chart"
                            />
                            <button
                              type="button"
                              onClick={() => scrollToBlock(summaryBlockRef, 'summary')}
                              className={`alphas-details__actions-item alphas-details__actions-item--summary ${resultTab === 'summary' ? 'alphas-details__actions-item--active' : ''}`}
                              title="IS Summary"
                            />
                            {revealed && (
                              <button
                                type="button"
                                onClick={() => scrollToBlock(correlationBlockRef, 'correlation')}
                                className={`alphas-details__actions-item alphas-details__actions-item--correlation ${resultTab === 'correlation' ? 'alphas-details__actions-item--active' : ''}`}
                                title="Correlation"
                              />
                            )}
                            {revealed && (
                              <button
                                type="button"
                                onClick={() => scrollToBlock(testingStatusBlockRef, 'testingStatus')}
                                className={`alphas-details__actions-item alphas-details__actions-item--testingStatus ${resultTab === 'testingStatus' ? 'alphas-details__actions-item--active' : ''}`}
                                title="IS Testing Status"
                              />
                            )}
                            <button
                              type="button"
                              onClick={() => scrollToBlock(propertiesBlockRef, 'properties')}
                              className={`alphas-details__actions-item alphas-details__actions-item--properties ${resultTab === 'properties' ? 'alphas-details__actions-item--active' : ''}`}
                              title="Properties"
                            />
                          </div>
                          <button
                            type="button"
                            onClick={() => setCustomizeMenuOpen((v) => !v)}
                            className="alphas-details__action-settings"
                            title="Customize Alpha Details Menu"
                            aria-expanded={customizeMenuOpen}
                          />
                        </div>
                      )}

                      <div id="alphas-details-sections" className="alphas-details-sections" style={{ flex: 1, overflowY: 'auto', padding: '16px' }}>
                      <div className="alphas-details-sections__content" style={{ display: 'flex', flexDirection: 'column' }}>
                        {!isShowTestPeriodDisabled && hasResult && (
                          <div
                            className="alphas-details__test-period-control"
                            style={{ display: 'flex', alignItems: 'center', gap: 12, backgroundColor: '#e9dfb8', padding: '12px 16px', marginBottom: 16, borderRadius: 4 }}
                          >
                            <button
                              type="button"
                              className="button button--secondary intro-step-7-1"
                              style={{ backgroundColor: '#58677a', color: '#fff', padding: '8px 16px', borderRadius: 5, border: 'none', flexShrink: 0 }}
                              onClick={() => {
                                setShowTestPeriod((v) => {
                                  const next = !v;
                                  setSummaryPeriod(next ? 'TEST' : 'TRAIN');
                                  return next;
                                });
                              }}
                            >
                              {showTestPeriod ? 'Hide test period' : 'Show test period'}
                            </button>
                            <span style={{ color: '#5c4a1a', fontSize: 13 }}>
                              Test period and overall stats are hidden by default when test period is specified.
                            </span>
                          </div>
                        )}
                        <div
                          ref={chartBlockRef}
                          id="alphas-chart"
                          className="intro-step-7 alphas-details-content__box intro-step-7 alphas-details-content__box--has-navigator"
                          style={{ order: customizeMenuOrder.indexOf('chart') + 1 }}
                        >
                          {hasResult && (
                            <div className="chart__header" style={ddChartRange.open ? { position: 'relative', zIndex: 20 } : undefined}>
                              <div className="chart__title"><span>Chart</span></div>
                              <div
                                ref={ddChartRange.ref}
                                role="listbox"
                                aria-expanded={ddChartRange.open}
                                className="ui fluid selection dropdown dropdown-custom chart__dropdown"
                                tabIndex={0}
                                onClick={ddChartRange.toggle}
                              >
                                <div className="divider text">{chartRangeLabel}</div>
                                <i aria-hidden="true" className="dropdown icon" />
                                <div
                                  className={`menu transition${ddChartRange.open ? ' visible' : ''}`}
                                  style={{ position: 'absolute', zIndex: 11, display: ddChartRange.open ? 'block' : 'none' }}
                                >
                                  <div
                                    role="option"
                                    aria-disabled="true"
                                    className="disabled item"
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    <span className="text">Performance</span>
                                  </div>
                                  {(['PnL', 'Sharpe', 'Turnover'] as const).map((label) => (
                                    <div
                                      key={label}
                                      role="option"
                                      aria-selected={chartRangeLabel === label}
                                      className={`item ${chartRangeLabel === label ? 'active selected' : ''}`}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        setChartRangeLabel(label);
                                        ddChartRange.setOpen(false);
                                      }}
                                    >
                                      <span className="text">{label}</span>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            </div>
                          )}
                          <ResultPanel
                            trangThai={trangThai}
                            tienDo={tienDo}
                            ketQua={ketQua}
                            loi={loiMessage}
                            onHuy={handleCancelSimulation}
                            hideMetricsBar
                            testPeriodYears={isShowTestPeriodDisabled ? 0 : Number(settings.test_period_years ?? 0)}
                            revealed={revealed}
                            metric={chartRangeLabel}
                          />
                          {hasResult && <div className="chart__zoom-out" />}
                        </div>

                        {hasResult && (() => {
                          type YearMetric = { sharpe?: number; turnover?: number; fitness?: number; returns?: number; max_drawdown?: number; margin?: number; long_count?: number; short_count?: number };
                          const yearlyRows = Object.entries(
                            (ketQua?.yearly_metrics as Record<string, YearMetric> | null | undefined) ?? {}
                          ).sort(([a], [b]) => a.localeCompare(b));

                          const trainTest = ketQua?.train_test_metrics as
                            | { train?: YearMetric; test?: YearMetric }
                            | null
                            | undefined;
                          const activeMetrics: YearMetric =
                            summaryPeriod === 'TRAIN'
                              ? trainTest?.train ?? {}
                              : summaryPeriod === 'TEST'
                                ? trainTest?.test ?? {}
                                : {
                                    sharpe: ketQua?.sharpe,
                                    turnover: ketQua?.turnover ?? undefined,
                                    fitness: ketQua?.fitness ?? undefined,
                                    returns: ketQua?.returns,
                                    max_drawdown: ketQua?.max_drawdown,
                                    margin: ketQua?.margin ?? undefined,
                                  };

                          return (
                            <div ref={summaryBlockRef} id="alphas-summary" className="alphas-details-content__box" style={{ marginTop: 24, order: customizeMenuOrder.indexOf('summary') + 1 }}>
                              <div className="summary__header">
                                <div className="summary__title">IS Summary</div>
                                <ul className="summary__stage">
                                  <li className="summary__stage-label"><span>Period</span></li>
                                  {(isShowTestPeriodDisabled ? (['IS'] as const) : (['TRAIN', 'TEST', 'IS'] as const)).map((p) => {
                                    const available = p === 'TRAIN' ? true : revealed;
                                    return (
                                      <li className="summary__stage-item" key={p}>
                                        <button
                                          type="button"
                                          onClick={available ? () => setSummaryPeriod(p) : undefined}
                                          disabled={!available}
                                          className={`summary__stage-item-btn ${available ? 'summary__stage-item-btn--available' : 'summary__stage-item-btn--unavailable'} ${summaryPeriod === p ? 'summary__stage-item-btn--active' : ''}`}
                                        >
                                          {p}
                                        </button>
                                      </li>
                                    );
                                  })}
                                  <li className="summary__stage-item">
                                    <button type="button" disabled className="summary__stage-item-btn summary__stage-item-btn--unavailable" title="Chưa có ở Tier 1 -- chỉ có sau khi submit lên pool (Tier 2)">
                                      OS
                                    </button>
                                  </li>
                                </ul>
                              </div>

                              <div className="summary__status-container">
                                <div className="summary__status">
                                  <div className="summary__status-button">
                                    <div
                                      className={`summary__status-button-icon summary__status-button-icon--${
                                        ketQua?.is_gate_pass === true
                                          ? fitnessRatingIconSuffix(formatFitnessRating(ketQua?.fitness, ketQua?.fitness_rating))
                                          : 'inferior'
                                      }`}
                                    />
                                    {ketQua?.is_gate_pass === true
                                      ? formatFitnessRating(ketQua?.fitness, ketQua?.fitness_rating)
                                      : 'Needs Improvement'}
                                  </div>
                                </div>
                                <div className="summary__status">
                                  <div className="summary__status-button summary__status-button--classification">
                                    <div className="summary__status-button-icon summary__status-button-icon--classification" />
                                    <div className="summary__status-classification-text">
                                      Single Data Set Alpha
                                    </div>
                                    <TooltipWbs id="matching-classification" btnClassName="tooltip-wbs__btn--theme" />
                                  </div>
                                </div>
                              </div>

                              <div className="accordion ui">
                              <div className={`title${summaryMetricsOpen ? ' active' : ''}`}>
                                <div className="title sumary__metrics">
                                  <div className="summary-metrics-aggregate">
                                    <div className="summary-metrics-aggregate-title"><span>Aggregate Data</span></div>
                                    <div className="summary-metrics-aggregate-data" />
                                  </div>
                                  {[
                                    { label: 'Sharpe', id: 'sharpe', value: formatMetric(activeMetrics.sharpe) },
                                    { label: 'Turnover', id: 'turnover', value: formatMetric(activeMetrics.turnover, 'percent', 1) },
                                    { label: 'Fitness', id: 'fitness', value: formatMetric(activeMetrics.fitness) },
                                    { label: 'Returns', id: 'returns', value: formatMetric(activeMetrics.returns, 'percent') },
                                    { label: 'Drawdown', id: 'drawdown', value: formatMetric(activeMetrics.max_drawdown, 'percent') },
                                    { label: 'Margin', id: 'margin', value: formatMetric(activeMetrics.margin, 'permyriad') },
                                  ].map((stat) => (
                                    <div className="summary-metrics-info" key={stat.label}>
                                      <div className="summary-metrics-info summary-metrics-info--title">
                                        {stat.label}
                                        <TooltipWbs id={stat.id} />
                                      </div>
                                      <div className="summary-metrics-info summary-metrics-info--data">{stat.value}</div>
                                    </div>
                                  ))}
                                  <div
                                    className={`summary__metrics-arrow summary__metrics-arrow--${summaryMetricsOpen ? 'up' : 'down'}`}
                                    onClick={() => setSummaryMetricsOpen((v) => !v)}
                                    style={{ cursor: 'pointer' }}
                                  />
                                </div>
                              </div>

                              <div className={`content${summaryMetricsOpen ? ' active' : ''}`}>
                                <div className="content">
                                  <table className="ui small table summary-table">
                                    <thead>
                                      <tr className="summary-table-head summary-table-head--simulation summary-table-head--is">
                                        <th className="summary-table-cell-left"><span>Year</span></th>
                                        <th className="summary-table-cell-right"><span>Sharpe</span></th>
                                        <th className="summary-table-cell-right"><span>Turnover</span></th>
                                        <th className="summary-table-cell-right"><span>Fitness</span></th>
                                        <th className="summary-table-cell-right"><span>Returns</span></th>
                                        <th className="summary-table-cell-right"><span>Drawdown</span></th>
                                        <th className="summary-table-cell-right"><span>Margin</span></th>
                                        <th className="summary-table-cell-right"><span>Long Count</span></th>
                                        <th className="summary-table-cell-right"><span>Short Count</span></th>
                                      </tr>
                                    </thead>
                                    <tbody>
                                      {(() => {
                                        const testYearsCount = isShowTestPeriodDisabled ? 0 : Number(settings.test_period_years ?? 0);
                                        const testYears = new Set(
                                          testYearsCount > 0 ? yearlyRows.slice(-testYearsCount).map(([year]) => year) : []
                                        );
                                        const visibleRows = yearlyRows.filter(([year]) => !testYears.has(year) || revealed);
                                        if (visibleRows.length === 0) {
                                          return (
                                            <tr className="summary-table-body summary-table-body--simulation summary-table-body--is">
                                              <td className="summary-table-cell-left" colSpan={9}>Chưa có dữ liệu theo năm</td>
                                            </tr>
                                          );
                                        }
                                        return visibleRows.map(([year, m]) => (
                                          <tr
                                            key={year}
                                            className={`summary-table-body summary-table-body--simulation summary-table-body--is stage-${testYears.has(year) ? 'TEST' : 'TRAIN'}`}
                                          >
                                            <td className="summary-table-cell-left">{year}</td>
                                            <td className="summary-table-cell-right">{formatMetric(m.sharpe)}</td>
                                            <td className="summary-table-cell-right">{formatMetric(m.turnover, 'percent', 1)}</td>
                                            <td className="summary-table-cell-right">{formatMetric(m.fitness)}</td>
                                            <td className="summary-table-cell-right">{formatMetric(m.returns, 'percent')}</td>
                                            <td className="summary-table-cell-right">{formatMetric(m.max_drawdown, 'percent')}</td>
                                            <td className="summary-table-cell-right">{formatMetric(m.margin, 'permyriad')}</td>
                                            <td className="summary-table-cell-right">
                                              {m.long_count !== undefined ? String(m.long_count) : '—'}
                                            </td>
                                            <td className="summary-table-cell-right">
                                              {m.short_count !== undefined ? String(m.short_count) : '—'}
                                            </td>
                                          </tr>
                                        ));
                                      })()}
                                    </tbody>
                                  </table>
                                </div>
                              </div>
                              </div>
                            </div>
                          );
                        })()}

                        {hasResult && revealed && (
                          <div ref={correlationBlockRef} id="alphas-correlation" className="alphas-details-content__box" style={{ marginTop: 24, order: customizeMenuOrder.indexOf('correlation') + 1 }} data-testid="correlation-panel">
                            <div className="correlation__title"><span>Correlation</span></div>
                            <div className="correlation__content">
                              <div className="accordion ui">
                              <div
                                className={`title correlation__content-status${correlationOpen ? ' active' : ''}`}
                              >
                                <div className="correlation__content-status-title"><span>Self Correlation</span></div>
                                <div className="correlation__content-status-higher">
                                  <div className="correlation__content-status-higher-title">
                                    <span>Maximum</span>
                                    <TooltipWbs id="correlation-max" />
                                  </div>
                                  <div className="correlation__content-status-higher-value">
                                    {ketQua?.self_correlation_max !== undefined && ketQua?.self_correlation_max !== null
                                      ? ketQua.self_correlation_max.toFixed(4)
                                      : '-'}
                                  </div>
                                </div>
                                <div className="correlation__content-status-higher">
                                  <div className="correlation__content-status-higher-title">
                                    <span>Minimum</span>
                                    <TooltipWbs id="correlation-min" />
                                  </div>
                                  <div className="correlation__content-status-higher-value">
                                    {ketQua?.self_correlation_min !== undefined && ketQua?.self_correlation_min !== null
                                      ? ketQua.self_correlation_min.toFixed(4)
                                      : '-'}
                                  </div>
                                </div>
                                <div className="correlation__content-status-time">
                                  <div className="correlation__content-status-time-title">
                                    Last Run: {ketQua?.self_correlation_checked_at
                                      ? formatDateTime(new Date(ketQua.self_correlation_checked_at), 'EEE, MM/dd/yyyy, h:mm a')
                                      : '-'}
                                  </div>
                                  <div
                                    className={`correlation__content-status-time-refresh${selfCorrBusy ? ' animate-spin' : ''}`}
                                    onClick={() => {
                                      setCorrelationOpen(true);
                                      guiSelfCorrelation(false);
                                    }}
                                    style={{ cursor: 'pointer' }}
                                  />
                                  <div
                                    className={`correlation__content-status-arrow correlation__content-status-arrow--${correlationOpen ? 'up' : 'down'}`}
                                    onClick={() => {
                                      setCorrelationOpen((v) => !v);
                                      if (!ketQua?.self_correlation_request_id) guiSelfCorrelation(false);
                                    }}
                                    style={{ cursor: 'pointer' }}
                                  />
                                </div>
                              </div>
                              </div>
                              <div
                                className={`content${correlationOpen ? ' active' : ''}`}
                                style={{ display: correlationOpen ? undefined : 'none' }}
                              >
                                {selfCorrErrorMsg ? (
                                  <div className="correlation__no-results">
                                    <span>Self-correlation check failed: {selfCorrErrorMsg}</span>
                                  </div>
                                ) : (
                                  (() => {
                                    const rows = ketQua?.self_correlation_correlated_alphas as
                                      | Array<{
                                          alpha_id: number;
                                          alpha_name: string;
                                          universe: string;
                                          rho: number;
                                          sharpe?: number | null;
                                          returns?: number | null;
                                          turnover?: number | null;
                                          fitness?: number | null;
                                          margin?: number | null;
                                        }>
                                      | null
                                      | undefined;
                                    return rows && rows.length > 0 ? (
                                      <table cellSpacing={0} className="correlation__table">
                                        <thead>
                                          <tr className="correlation__table-properties">
                                            <th className="string">Name</th><th className="string">Universe</th>
                                            <th className="number">Correlation</th><th className="number">Sharpe</th>
                                            <th className="number">Returns</th><th className="number">Turnover</th>
                                            <th className="number">Fitness</th><th className="number">Margin</th>
                                          </tr>
                                          <tr className="correlation__table-self-row">
                                            <td><span>{alphaName || 'anonymous'}</span> (<span>current</span>)</td>
                                            <td className="string">{resolvedUniverse}</td>
                                            <td className="number">1.0000</td>
                                            <td className="number">{formatMetric(ketQua?.sharpe)}</td>
                                            <td className="number">{formatMetric(ketQua?.returns, 'percent')}</td>
                                            <td className="number">{formatMetric(ketQua?.turnover, 'percent', 1)}</td>
                                            <td className="number">{formatMetric(ketQua?.fitness)}</td>
                                            <td className="number">{formatMetric(ketQua?.margin, 'permyriad')}</td>
                                          </tr>
                                          <tr className="correlation__table-white-row">
                                            <td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td>
                                          </tr>
                                        </thead>
                                        <tbody className="correlation__table-content">
                                          {rows.map((row) => (
                                            <tr key={row.alpha_id}>
                                              <td>
                                                <a className="correlation__table-content-link" href={`/alpha/${row.alpha_id}`} target="_blank" rel="noopener noreferrer">
                                                  <span>{row.alpha_name}</span>
                                                </a>
                                              </td>
                                              <td className="string">{row.universe}</td>
                                              <td className="number">{row.rho.toFixed(4)}</td>
                                              <td className="number">{formatMetric(row.sharpe)}</td>
                                              <td className="number">{formatMetric(row.returns, 'percent')}</td>
                                              <td className="number">{formatMetric(row.turnover, 'percent', 1)}</td>
                                              <td className="number">{formatMetric(row.fitness)}</td>
                                              <td className="number">{formatMetric(row.margin, 'permyriad')}</td>
                                            </tr>
                                          ))}
                                        </tbody>
                                      </table>
                                    ) : (
                                      <div className="correlation__no-results"><span>There are no self-correlated alphas.</span></div>
                                    );
                                  })()
                                )}
                              </div>
                            </div>
                          </div>
                        )}

                        {hasResult && revealed && (() => {
                          const checks = (ketQua?.is_gate as
                            | Array<{ name: string; status: string; message: string }>
                            | null
                            | undefined) ?? [];
                          const groups: Record<TestingStatusKey, typeof checks> = {
                            PASS: checks.filter((c) => c.status === 'PASS'),
                            FAIL: checks.filter((c) => c.status === 'FAIL'),
                            WARNING: canhBaoDonVi.map((m, i) => ({ name: `unit-warning-${i}`, status: 'WARNING', message: m })),
                            ERROR: checks.filter((c) => c.status === 'ERROR'),
                            PENDING: checks.filter((c) => c.status === 'PENDING'),
                          };
                          return (
                            <div ref={testingStatusBlockRef} id="alphas-testingStatus" className="alphas-details-content__box" style={{ marginTop: 24, order: customizeMenuOrder.indexOf('testingStatus') + 1 }} data-testid="testing-status-panel">
                              <div className="summary__header">
                                <div className="summary__title">IS Testing Status</div>
                              </div>
                              <div className="summary__testing">
                                <div className="sumary__testing-checks">
                                <div className="accordion ui">
                                  {TESTING_STATUS_KEYS.map((status) => {
                                    if (groups[status].length === 0) return null;
                                    const dotColor = status === 'PASS' ? '#47b74a' : status === 'FAIL' ? '#df5367' : status === 'WARNING' ? '#f7a74b' : '#7b8292';
                                    return (
                                      <div key={status} className={`sumary__testing-checks-${status}`}>
                                        <div
                                          className={`title sumary__testing-checks-title sumary__testing-checks-${status}-title${testingStatusOpen[status] ? ' active' : ''}`}
                                          onClick={() => setTestingStatusOpen((prev) => ({ ...prev, [status]: !prev[status] }))}
                                          style={{ cursor: 'pointer' }}
                                        >
                                          <div>{groups[status].length} {status}</div>
                                          <div className={`sumary__testing-checks-icon sumary__testing-checks-icon--${status}-${testingStatusOpen[status] ? 'up' : 'down'}`} />
                                        </div>
                                        <div className={`content${testingStatusOpen[status] ? ' active' : ''}`}>
                                          <ul className={`sumary__testing-checks-${status}-list`}>
                                            {groups[status].map((c) => (
                                              <li key={c.name} style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                                                <span
                                                  aria-hidden="true"
                                                  style={{ width: 6, height: 6, borderRadius: '50%', backgroundColor: dotColor, marginTop: 6, flexShrink: 0 }}
                                                />
                                                <div className="sumary__testing-checks-list">
                                                  <div>{status === 'WARNING' ? c.message : formatCheckMessage(c.message, c.name, status)}</div>
                                                </div>
                                              </li>
                                            ))}
                                          </ul>
                                        </div>
                                      </div>
                                    );
                                  })}
                                  {checks.length === 0 && canhBaoDonVi.length === 0 && (
                                    <div className="sumary__testing-checks-list">
                                      <div>Chưa có IS gate check nào cho lần chạy này.</div>
                                    </div>
                                  )}
                                </div>
                                </div>
                              </div>
                            </div>
                          );
                        })()}

                        <div ref={propertiesBlockRef} id="alphas-properties" className="alphas-details-content__box" style={{ marginTop: hasResult ? 24 : 16, order: customizeMenuOrder.indexOf('properties') + 1 }}>
                          <div className="alphas_properties">
                            <div>
                              <div className="ui grid grid-account">
                                <div className="sixteen wide computer sixteen wide mobile column">
                                  <header className="alphas_properties__header">
                                    <span>Properties</span>
                                    <div className="alphas_properties__header--save">
                                      <span>
                                        {currentSim?.currentAlphaId
                                          ? `Last saved ${formatDateTime(new Date(ketQua?.created_at ?? Date.now()), 'EEE, MM/dd/yyyy, h:mm a')}`
                                          : 'Simulate to save'}
                                      </span>
                                    </div>
                                  </header>
                                </div>
                                {currentSim?.currentAlphaId && (
                                  <div className="sixteen wide computer sixteen wide mobile column">
                                    <span className="alpha-id-copy alpha-properties__alpha-id">
                                      <span className="alpha-id-copy__label"><span>Alpha ID</span>:</span>
                                      <span className="alpha-id-copy__value">{currentSim.currentAlphaId}</span>
                                      <button
                                        type="button"
                                        className="copy-to-clipboard copy-to-clipboard--alpha-id"
                                        aria-label="Copy Alpha ID"
                                        onClick={() => {
                                          navigator.clipboard?.writeText(currentSim.currentAlphaId ?? '').catch(() => {});
                                        }}
                                      />
                                    </span>
                                  </div>
                                )}
                                <div className="eight wide computer sixteen wide mobile column">
                                  <div className="form__field-set form__field-set--alpha-properties">
                                    <label className="form__label"><span>Name</span></label>
                                    <div className="ui input form__input">
                                      <input
                                        name="name"
                                        placeholder="Currently 'anonymous'"
                                        type="text"
                                        value={alphaName}
                                        onChange={(e) => setAlphaName(e.target.value)}
                                      />
                                    </div>
                                    <div className="input__error" />
                                  </div>
                                </div>
                              </div>
                            </div>
                          </div>
                        </div>

                        <div
                          ref={customizeBlockRef}
                          id="block-customize"
                          className={`alphas-details-sections__settings${customizeMenuOpen ? ' alphas-details-sections__settings--active' : ''}`}
                          data-testid="customize-menu-panel"
                        >
                          <h3 className="alphas-details-sections__settings-title"><span>Customize Alpha Details Menu</span></h3>
                          <h4 className="alphas-details-sections__settings-subtitle">
                            <span>Drag the containers to rearrange the Alpha details menu.</span>
                          </h4>
                          <div className="alphas-details-sections__settings-content">
                            <DragDropContext onDragEnd={handleCustomizeMenuDragEnd}>
                              <Droppable droppableId="customize-menu-sortable">
                                {(droppableProvided) => (
                                  <div
                                    className="alphas-details-sections__settings-sortable"
                                    ref={droppableProvided.innerRef}
                                    {...droppableProvided.droppableProps}
                                  >
                                    {customizeMenuOrder.map((key, index) => (
                                      <Draggable key={key} draggableId={key} index={index}>
                                        {(draggableProvided) => (
                                          <div
                                            ref={draggableProvided.innerRef}
                                            {...draggableProvided.draggableProps}
                                            {...draggableProvided.dragHandleProps}
                                            className={`alphas-details-sections__settings-sortable-item alphas-details-sections__settings-sortable-item--${key}`}
                                            role="button"
                                          >
                                            <span>{CUSTOMIZE_MENU_ITEMS[key]}</span>
                                          </div>
                                        )}
                                      </Draggable>
                                    ))}
                                    {droppableProvided.placeholder}
                                  </div>
                                )}
                              </Droppable>
                            </DragDropContext>
                            <div className="alphas-details-sections__settings-actions">
                              <button
                                type="button"
                                className="button button--secondary"
                                onClick={() => setCustomizeMenuOrder(CUSTOMIZE_MENU_DEFAULT_ORDER)}
                              >
                                <span>Reset</span>
                              </button>
                              <button
                                type="button"
                                className="button button--primary"
                                onClick={() => setCustomizeMenuOpen(false)}
                              >
                                <span>Apply</span>
                              </button>
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
                {(() => {
                  if (!submitSuccessMsg && !submitFailMsg) return null;
                  return (
                    <div className="alphas__footer-messages">
                      <div id="alphas-details-content__content" className="alphas__message">
                        <div className="flash-messages-container">
                          {submitSuccessMsg && (
                            <div className="flash-messages flash-messages--not-blink flash-messages--info">
                              <div className="flash-messages__content">
                                <ul className="flash-messages__list">
                                  <li className="flash-messages__item">
                                    <div className="flash-messages__container">Alpha submitted successfully</div>
                                  </li>
                                </ul>
                              </div>
                              <div
                                className="flash-messages__close"
                                onClick={() => setSubmitSuccessMsg(false)}
                                style={{ cursor: 'pointer' }}
                              />
                            </div>
                          )}
                          {submitFailMsg && (
                            <div className="flash-messages flash-messages--not-blink flash-messages--error">
                              <div className="flash-messages__content">
                                <ul className="flash-messages__list">
                                  <li className="flash-messages__item">
                                    <div className="flash-messages__container">
                                      Cannot submit Alpha: {ketQua?.is_gate?.filter((c) => c.status === 'FAIL').length ?? 0} test failed
                                    </div>
                                  </li>
                                </ul>
                              </div>
                              <div
                                className="flash-messages__close"
                                onClick={() => setSubmitFailMsg(false)}
                                style={{ cursor: 'pointer' }}
                              />
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })()}
              </div>

                    <div className="editor-bottom-bar-right editor-bottom-bar-right--has-results" style={{ flex: '0 0 auto' }}>
                      <div className="editor-bottom-bar__bottom-buttons">
                        {hasResult && !isShowTestPeriodDisabled && !revealed ? (
                          <button
                            type="button"
                            className="button button--primary"
                            onClick={() => {
                              setShowTestPeriod(true);
                              setSummaryPeriod('TEST');
                            }}
                          >
                            <span>Show test period</span>
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => guiSelfCorrelation(true)}
                            disabled={isCheckDisabled}
                            className="editor-button editor-bottom-bar__bottom-button"
                          >
                            <span className="editor-button__text"><span>Check Submission</span></span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={handleSubmitAlpha}
                          disabled={isSubmitDisabled}
                          className="intro-step-10 editor-button editor-bottom-bar__bottom-button editor-bottom-bar__bottom-button--green"
                        >
                          <span className="editor-button__text"><span>Submit Alpha</span></span>
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
  ) : null;

  return (
    <div className="app-simulate" style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <div className="editor" style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <div className="editor-close-tab__hide" />

        <div className="editor-tabs">
          <div className="scrollbar-container editor-tabs editor-tabs__wrapper editor-tabs__parent ps">
            <div className="smooth-dnd-container horizontal" style={{ display: 'flex', flexDirection: 'row' }}>
              {simulations.map((sim) => {
                const isActive = simulationId === sim.id;
                return (
                  <div key={sim.id} className="smooth-dnd-draggable-wrapper">
                    <div
                      role="button"
                      tabIndex={0}
                      onClick={() => setSimulationId(sim.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') setSimulationId(sim.id);
                      }}
                      className={`editor-tabs__tab-element ${isActive ? 'editor-tabs__tab-element--active' : ''}`}
                      style={{ width: 200 }}
                    >
                      <div className="contexify-wrapper">
                        <div className="editor-tabs__tab-inside-element">
                          <span
                            className="editor-tabs__tab-element editor-tabs__tab-element--active-progress"
                            style={{ width: `${isActive && trangThai === 'dang-chay' ? tienDo : 0}%` }}
                          />
                          <span className={`editor-tabs__tab-inside-element__alpha-icon ${isActive ? 'active-tab' : ''}`} />
                          <div className={`editor-tabs__tab-text ${isActive ? 'editor-tabs__tab-text--active' : ''}`}>
                            {sim.name}
                          </div>
                          <span
                            className={`editor-tabs__tab-dot editor-tabs__tab-dot--${
                              sim.error ? 'error' : sim.coCanhBaoDonVi ? 'warning' : sim.backendSimulationId ? 'completed' : 'new'
                            }`}
                          />
                          {simulations.length > 1 && (
                            <span
                              className="editor-tabs__tab-cross"
                              onClick={(e) => {
                                e.stopPropagation();
                                handleDeleteSimulation(sim.id);
                              }}
                              title="Close tab"
                            />
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="editor-tabs__new-tab-element">
            <div className="editor-tabs__new-tab-dropdown-element">
              <div
                role="button"
                tabIndex={0}
                onClick={handleAddSimulation}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') handleAddSimulation();
                }}
                className="editor-tabs__new-tab-dropdown-element__button"
                title="Add tab"
              >
                <span className="editor-tabs__new-tab-icon">+</span>
              </div>
            </div>
          </div>

          <div className="editor-tabs__dropdown-menu ui dropdown" ref={ddTabList.ref} style={{ position: 'relative' }}>
            <div
              role="button"
              tabIndex={0}
              onClick={ddTabList.toggle}
              className="editor-tabs__dropdown-button"
            >
              <span className="editor-tabs__dropdown-button__arrow" />
            </div>
            {ddTabList.open && (
              <div className="menu transition visible" style={{ position: 'absolute', zIndex: 11, right: 0, minWidth: 160 }}>
                {simulations.map((sim) => (
                  <div
                    key={sim.id}
                    role="option"
                    aria-selected={simulationId === sim.id}
                    className={`item ${simulationId === sim.id ? 'active selected' : ''}`}
                    style={{ width: '100%', boxSizing: 'border-box' }}
                    onClick={() => {
                      setSimulationId(sim.id);
                      ddTabList.setOpen(false);
                    }}
                  >
                    <span className="text" style={{ display: 'block', maxWidth: '100%' }}>{sim.name}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div
            className="editor-top-bar-right"
            style={
              rightTab
                ? {
                    flex: '0 0 auto',
                    maxWidth: 'none',
                    width: `${100 - leftPanelWidthPercent}%`,
                    justifyContent: 'flex-start',
                    paddingLeft: 16,
                  }
                : undefined
            }
          >
            <div className="editor-top-bar-right__filters">
              <div
                role="checkbox"
                aria-checked={openTabs.includes('code')}
                tabIndex={0}
                onClick={() => toggleTab('code')}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleTab('code'); }
                }}
                className={`editor__checkbox ${openTabs.includes('code') ? 'editor__checkbox--selected' : ''}`}
                style={{ cursor: 'pointer' }}
              >
                <div className="code-checkbox__block" />
                <div className="code-checkbox__label">
                  <span>Code</span>
                </div>
              </div>
              <div
                role="checkbox"
                aria-checked={openTabs.includes('results')}
                tabIndex={0}
                onClick={() => toggleTab('results')}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleTab('results'); }
                }}
                className={`editor__checkbox editor__checkbox-results ${openTabs.includes('results') ? 'editor__checkbox--selected' : ''}`}
                style={{ cursor: 'pointer' }}
              >
                <div className="code-checkbox__block" />
                <div className="code-checkbox__label">
                  <span>Results</span>
                </div>
              </div>
              <div
                role="checkbox"
                aria-label="Learn"
                aria-checked={openTabs.includes('learn')}
                tabIndex={0}
                onClick={() => toggleTab('learn')}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleTab('learn'); }
                }}
                className={`editor__checkbox ${openTabs.includes('learn') ? 'editor__checkbox--selected' : ''}`}
                style={{ cursor: 'pointer', display: 'none' }}
              >
                <div className="code-checkbox__block" />
                <div className="code-checkbox__label">
                  <span>Learn</span>
                </div>
              </div>
              <div
                role="checkbox"
                aria-label="Data"
                aria-checked={openTabs.includes('data')}
                tabIndex={0}
                onClick={() => toggleTab('data')}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleTab('data'); }
                }}
                className={`editor__checkbox ${openTabs.includes('data') ? 'editor__checkbox--selected' : ''}`}
                style={{ cursor: 'pointer', display: 'none' }}
              >
                <div className="code-checkbox__block" />
                <div className="code-checkbox__label">
                  <span>Data</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="editor-instance" style={{ flex: 1, display: 'flex', minHeight: 0 }}>
          <div className="editor-panels" style={{ flex: 1, display: 'flex', width: '100%', minHeight: 0 }}>
            <div
              ref={containerRef}
              className="SplitPane SplitPane-vertical"
              style={{ display: 'flex', flexDirection: 'row', width: '100%', height: '100%' }}
            >
              <div
                className="SplitPane1"
                style={{
                  display: 'flex',
                  width: rightTab ? `${leftPanelWidthPercent}%` : '100%',
                  overflow: 'hidden',
                  order: 1,
                  flexDirection: 'column',
                  position: 'relative',
                }}
              >
                {leftTab === 'learn' && <LearnContent />}
                {leftTab === 'data' && <DataExplorerContent />}
                {leftTab === 'results' && resultsPanel}
                {showCode && (
                <div className="editor-code" style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
                  <div className="editor-top-bar-left" style={{ flex: '0 0 auto', position: 'relative' }}>
                    <div className="editor-top-bar-left__filters">
                      <button
                        type="button"
                        onClick={() => toggleTab('code')}
                        className={`ui ${showCode ? 'active' : ''} button editor-top-bar-left__filters--buttons`}
                      >
                        <span>Code</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => toggleTab('results')}
                        className={`ui ${showResults ? 'active' : ''} button editor-top-bar-left__filters--buttons`}
                      >
                        <span>Results</span>
                      </button>
                    </div>
                    <div className="editor-top-bar-left__expression-settings">
                      <div className="intro-step-2 editor-top-bar-left__settings-button">
                        <button
                          type="button"
                          onClick={() => setIsSettingsOpen((v) => !v)}
                          className="ui button editor-top-bar-left__settings-btn"
                          title="Settings"
                        >
                          Settings
                        </button>
                      </div>
                      <div className="editor-top-bar-left__type-label">
                        <span>{breadcrumbText}</span>
                      </div>

                      {isSettingsOpen && (
                        <SettingsModal
                          open={isSettingsOpen}
                          settings={settings}
                          onApply={(newSettings) => {
                            updateCurrentSim({
                              settings: newSettings,
                              universe: newSettings.universe || DEFAULT_UNIVERSE,
                            });
                            const hasTp = Number(newSettings.test_period_years ?? 0) > 0;
                            if (!hasTp) {
                              setSummaryPeriod('IS');
                              setShowTestPeriod(false);
                            } else if (!showTestPeriod) {
                              setSummaryPeriod('TRAIN');
                            }
                          }}
                          onClose={() => setIsSettingsOpen(false)}
                        />
                      )}
                    </div>
                  </div>

                  <div className="editor-code__streak-indicator-bar" style={{ display: 'none' }}>
                    <div />
                    <div className="streak-indicator__container">
                      <div className="streak-indicator">
                        <div className="streak-indicator-icon__container">
                          <div className="streak-indicator-icon streak-indicator-icon--active" />
                        </div>
                        <span className="streak-indicator__text"><span>Streak: </span></span>
                        <strong>1</strong>
                        <span className="streak-indicator__text"><span> day</span></span>
                      </div>
                    </div>
                    <div className="flash-messages__close" />
                  </div>

                  <div className="editor-code__wrapper editor-code__wrapper--vs-dark" style={{ flex: 1, minHeight: 0 }}>
                    <Editor
                      height="100%"
                      defaultLanguage={FASTEXPR_LANGUAGE_ID}
                      beforeMount={registerFastExprLanguage}
                      value={currentSim?.code || ''}
                      onChange={(value) => updateCurrentSim({ code: value || '' })}
                      theme={editorTheme === 'vs-dark' ? FASTEXPR_DARK_THEME : FASTEXPR_LIGHT_THEME}
                      options={{
                        minimap: { enabled: false },
                        fontFamily: 'Consolas, "Courier New", monospace',
                        fontSize: 14,
                        lineNumbers: 'on',
                        scrollBeyondLastLine: false,
                        automaticLayout: true,
                        tabSize: 2,
                        wordWrap: 'on',
                        padding: { top: 8, bottom: 16 },
                      }}
                    />

                    <div className="editor-code__bottom-actions">
                      <div className="editor-code__buttons">
                        <button
                          type="button"
                          aria-label="Clone this Alpha in a new tab"
                          onClick={handleCloneSimulation}
                          className="ui button editor-code__clone-button"
                        >
                          <span className="editor-tabs__new-tab-icon" aria-hidden="true">+</span>
                          <span className="editor-tabs__new-tab-text"><span>Clone this Alpha in a new tab</span></span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditorTheme('light')}
                          aria-pressed={editorTheme === 'light'}
                          className="editor-code__buttons--light"
                        />
                        <button
                          type="button"
                          onClick={() => setEditorTheme('vs-dark')}
                          aria-pressed={editorTheme === 'vs-dark'}
                          className="editor-code__buttons--dark"
                        />
                      </div>
                      <div className="editor-code__flash-message">
                        {hienThanhCam && (
                          <div className="flash-messages flash-messages--not-blink flash-messages--warning" data-testid="unit-warning-banner">
                            <div className="flash-messages__content">
                              <ul className="flash-messages__list">
                                <li className="flash-messages__item">
                                  <div className="flash-messages__container">{canhBaoDonVi.join('; ')}</div>
                                </li>
                              </ul>
                            </div>
                            <div
                              className="flash-messages__close"
                              role="button"
                              aria-label="Close unit warning"
                              onClick={() => setThanhCamDaDongCho(activeBackendSimId)}
                              style={{ cursor: 'pointer' }}
                            />
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className={`editor-bottom-bar-left-monaco ${isSimulateDisabled ? 'editor-bottom-bar-left-monaco--disabled' : ''} editor-bottom-bar-left-monaco--is-code`}>
                    <div className="editor-button-container">
                      <button
                        type="button"
                        onClick={() => {
                          if (!isCodeEmpty && !currentSim?.backendSimulationId) {
                            setPendingExampleChange(true);
                            return;
                          }
                          const vidu = ALPHA_EXAMPLES[Math.floor(Math.random() * ALPHA_EXAMPLES.length)];
                          updateCurrentSim({ code: vidu });
                        }}
                        className="intro-step-4 editor-button--example editor-button editor-button--is-code"
                      >
                        <i aria-hidden="true" className="lightbulb outline icon" style={{ outline: 'none' }} />
                        <span className="editor-button__text"><span>Example</span></span>
                      </button>
                    </div>
                    <div className={`editor-simulate ${isSimulateDisabled ? 'editor-simulate--disabled' : ''} editor-simulate--is-code`}>
                      <div className={`editor-simulate-button ${isSimulateDisabled ? 'editor-simulate-button--disabled' : ''} editor-simulate-button--is-code`}>
                        <button
                          type="button"
                          onClick={handleSimulate}
                          disabled={isSimulateDisabled}
                          className={`intro-step-5 editor-simulate-button-text ${isSimulateDisabled ? 'editor-simulate-button-text--disabled' : ''} editor-simulate-button-text--is-code`}
                        >
                          <span>Simulate</span>
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
                )}
              </div>

              {rightTab && (
                <PanelResizeHandler
                  onResize={handleResize}
                  onResizeEnd={handleResizeEnd}
                  isResizing={isResizing}
                />
              )}

              <div
                className="SplitPane2"
                style={{
                  display: rightTab ? 'flex' : 'none',
                  flex: '1 1 0%',
                  overflow: 'hidden',
                  order: 3,
                  flexDirection: 'column',
                }}
              >
                {rightTab === 'learn' && <LearnContent />}
                {rightTab === 'data' && <DataExplorerContent />}
                {rightTab === 'results' && resultsPanel}
              </div>
            </div>
          </div>
        </div>
      </div>

      <ConfirmChangeCodeModal
        open={pendingCloseTabId !== null}
        onOpenChange={(open) => !open && setPendingCloseTabId(null)}
        title="Are you sure you want to close this tab?"
        warningText="You will lose any progress if you close out of this tab."
        primaryLabel="Close Tab"
        onConfirm={() => {
          if (pendingCloseTabId) doDeleteSimulation(pendingCloseTabId);
          setPendingCloseTabId(null);
        }}
      />

      <ConfirmChangeCodeModal
        open={pendingExampleChange}
        onOpenChange={setPendingExampleChange}
        title="Are you sure you want to change the code?"
        warningText="You will lose any progress if you change the example."
        primaryLabel="Change Example"
        onConfirm={() => {
          const vidu = ALPHA_EXAMPLES[Math.floor(Math.random() * ALPHA_EXAMPLES.length)];
          updateCurrentSim({ code: vidu });
          setPendingExampleChange(false);
        }}
      />
    </div>
  );
}
