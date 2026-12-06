import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { format as formatDateTime } from 'date-fns';

import { toast } from 'sonner';
import { ApiError } from '@/lib/api/errors';

vi.mock('sonner', () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
  },
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock('@/lib/use-current-user', () => ({
  useCurrentUser: () => ({ user: { id: 1 }, isLoading: false }),
}));

vi.mock('next/dynamic', () => ({
  default: () => {
    return function DynamicComponent(props: {
      value?: string;
      onChange?: (value: string) => void;
    }) {
      return (
        <textarea
          role="textbox"
          value={props.value ?? ''}
          onChange={(e) => props.onChange?.(e.target.value)}
        />
      );
    };
  },
}));

const mocks = vi.hoisted(() => ({
  taoAlpha: vi.fn().mockResolvedValue({ id: 7 }),
  taoRun: vi.fn().mockResolvedValue({ id: 42, status: 'pending', progress: 0 }),
  capNhatAlpha: vi.fn().mockResolvedValue({ id: 7 }),
  statusHook: vi.fn(),
  resultHook: vi.fn(),
  triggerSelfCorrelation: vi.fn(),
  submitAlpha: vi.fn(),
  createAlphaPending: false,
}));

vi.mock('@/lib/api/queries/simulations', () => ({
  useCreateAlpha: () => ({ mutateAsync: mocks.taoAlpha, isPending: mocks.createAlphaPending }),
  useUpdateAlpha: () => ({ mutateAsync: mocks.capNhatAlpha, isPending: false }),
  useCreateSimulation: () => ({ mutateAsync: mocks.taoRun, isPending: false }),
  useSimulationStatus: (simulationId: number | null) =>
    simulationId !== null ? mocks.statusHook() : { data: undefined, isError: false },
  useSimulationResult: (simulationId: number | null, enabled: boolean) =>
    simulationId !== null && enabled ? mocks.resultHook() : { data: undefined, isError: false },
  useCancelSimulation: () => ({ mutate: vi.fn() }),
  useTriggerSelfCorrelation: mocks.triggerSelfCorrelation,
  SELF_CORRELATION_POLL_TIMEOUT_TICKS: 30,
}));

vi.mock('@/lib/api/queries/community-search', () => ({
  useCommunitySearch: () => ({ data: undefined, isFetching: false }),
}));

vi.mock('@/lib/api/queries/data-catalog', () => ({
  useDataFields: () => ({ data: undefined, isLoading: false, isError: false }),
}));

vi.mock('@/lib/api/queries/submission', () => ({
  useSubmitAlpha: mocks.submitAlpha,
}));

function hiddenCheckbox(label: string): HTMLElement {
  const el = screen.getAllByRole('checkbox', { hidden: true }).find((e) => e.getAttribute('aria-label') === label);
  if (!el) throw new Error(`Không thấy checkbox ẩn ${label}`);
  return el;
}

describe('trang /simulate', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    mocks.createAlphaPending = false;
    mocks.statusHook.mockReturnValue({ data: undefined, isError: false });
    mocks.resultHook.mockReturnValue({ data: undefined, isError: false });
    mocks.triggerSelfCorrelation.mockReturnValue({ mutate: vi.fn(), isPending: false });
    mocks.submitAlpha.mockReturnValue({ mutate: vi.fn(), isPending: false });
  });

  describe('nhớ tab qua sessionStorage, có hạn (2026-09-12)', () => {
    it('reload trong lúc còn hoạt động (savedAt gần đây) thì khôi phục đúng tab đã lưu', async () => {
      sessionStorage.setItem(
        'alpha.simulate.tabs',
        JSON.stringify({
          simulationId: 'sim-1',
          simulations: [{ id: 'sim-1', name: 'Simulation 1', status: 'pending', date: '2024-01-15', code: 'rank(open)', universe: 'TOP3000', backendSimulationId: null, currentAlphaId: null }],
          savedAt: Date.now(),
        }),
      );
      const { default: Page } = await import('./page');
      render(<Page />);
      expect(screen.getByDisplayValue('rank(open)')).toBeInTheDocument();
    });

    it('savedAt quá hạn (>30 phút) thì KHÔNG khôi phục, rơi về 1 tab trống mặc định', async () => {
      sessionStorage.setItem(
        'alpha.simulate.tabs',
        JSON.stringify({
          simulationId: 'sim-1',
          simulations: [{ id: 'sim-1', name: 'Simulation 1', status: 'pending', date: '2024-01-15', code: 'rank(open)', universe: 'TOP3000', backendSimulationId: null, currentAlphaId: null }],
          savedAt: Date.now() - 31 * 60 * 1000,
        }),
      );
      const { default: Page } = await import('./page');
      render(<Page />);
      expect(screen.queryByDisplayValue('rank(open)')).not.toBeInTheDocument();
      expect(screen.getAllByRole('textbox')[0]).toHaveValue('');
      expect(screen.getByText('Simulation 1')).toBeInTheDocument();
      expect(screen.queryByText('Simulation 2')).not.toBeInTheDocument();
    });

    it('dùng sessionStorage, KHÔNG dùng localStorage -- đóng tab trình duyệt (session mới) phải mất', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      const input = screen.getAllByRole('textbox')[0];
      fireEvent.change(input, { target: { value: 'rank(close)' } });
      await waitFor(() => expect(sessionStorage.getItem('alpha.simulate.tabs')).not.toBeNull());
      expect(localStorage.getItem('alpha.simulate.tabs')).toBeNull();
    });
  });

  it('dropdown danh sách tab: item không tràn ra ngoài .menu khi tên tab dài (2026-09-12)', async () => {
    const { default: Page } = await import('./page');
    const { container } = render(<Page />);
    fireEvent.click(container.querySelector('.editor-tabs__dropdown-button')!);
    const items = container.querySelectorAll('.editor-tabs__dropdown-menu .item');
    expect(items.length).toBeGreaterThan(0);
    items.forEach((item) => {
      expect(item).toHaveStyle({ width: '100%', boxSizing: 'border-box' });
      const text = item.querySelector('.text')!;
      expect(text).toHaveStyle({ display: 'block' });
    });
  });

  it('bấm Simulate lần đầu thì TẠO alpha rồi tạo run', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const nut = screen.getByRole('button', { name: 'Simulate' });
    expect(nut).toBeEnabled();
    fireEvent.click(nut);
    await waitFor(() => {
      expect(mocks.taoAlpha).toHaveBeenCalledOnce();
      expect(mocks.taoRun).toHaveBeenCalledOnce();
    });
    expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
    expect(screen.getByText(/Simulations usually take a few minutes or more/)).toBeInTheDocument();
  });

  it('lần thứ hai thì CẬP NHẬT alpha cũ, không tạo alpha mới', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const nut = screen.getByRole('button', { name: 'Simulate' });
    expect(nut).toBeEnabled();
    fireEvent.click(nut);
    await waitFor(() => {
      expect(mocks.taoRun).toHaveBeenCalledOnce();
    });

    mocks.statusHook.mockReturnValue({
      data: { status: 'completed', progress: 100 },
      isError: false,
    });
    fireEvent.change(input, { target: { value: 'rank(open)' } });
    await waitFor(() => {
      expect(nut).toBeEnabled();
    });

    mocks.taoAlpha.mockClear();
    expect(nut).toBeEnabled();
    fireEvent.click(nut);
    await waitFor(() => {
      expect(mocks.taoAlpha).toHaveBeenCalledWith(
        expect.objectContaining({ raw_code: 'rank(open)' })
      );
      expect(mocks.capNhatAlpha).not.toHaveBeenCalled();
    });
  });

  it('đổi settings thì alpha_id mới trả về từ run được cập nhật vào currentAlphaId', async () => {
    const { default: Page } = await import('./page');
    mocks.taoAlpha.mockResolvedValueOnce({ id: 11 });
    mocks.taoRun.mockResolvedValueOnce({ id: 101, alpha_id: 11, status: 'pending', progress: 0 });
    render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoRun).toHaveBeenCalledTimes(1);
    });
    expect(mocks.taoRun).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ alpha_id: 11, settings: expect.objectContaining({ decay: 0 }) }),
    );
    await waitFor(() => {
      expect(document.querySelector('.alpha-id-copy__value')?.textContent).toBe('11');
    });

    mocks.statusHook.mockReturnValue({
      data: { status: 'completed', progress: 100 },
      isError: false,
    });

    fireEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0]);
    const decayInput = screen.getByTestId('setting-decay');
    fireEvent.change(decayInput, { target: { value: '5' } });
    fireEvent.click(within(screen.getByTestId('settings-panel')).getByRole('button', { name: 'Apply' }));

    await waitFor(() => expect(simBtn).toBeEnabled());

    mocks.taoAlpha.mockResolvedValueOnce({ id: 12 });
    mocks.taoRun.mockResolvedValueOnce({ id: 102, alpha_id: 12, status: 'pending', progress: 0 });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoRun).toHaveBeenCalledTimes(2);
    });

    expect(mocks.taoAlpha).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        raw_code: 'rank(close)',
        settings: expect.objectContaining({ decay: 5 }),
      }),
    );
    expect(mocks.taoRun).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        alpha_id: 12,
        settings: expect.objectContaining({ decay: 5 }),
      }),
    );

    await waitFor(() => {
      expect(document.querySelector('.alpha-id-copy__value')?.textContent).toBe('12');
    });
  });

  it('đổi công thức thì alpha_id mới trả về từ run được cập nhật vào currentAlphaId', async () => {
    const { default: Page } = await import('./page');
    mocks.taoAlpha.mockResolvedValueOnce({ id: 21 });
    mocks.taoRun.mockResolvedValueOnce({ id: 201, alpha_id: 21, status: 'pending', progress: 0 });
    render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoRun).toHaveBeenCalledTimes(1);
    });
    await waitFor(() => {
      expect(document.querySelector('.alpha-id-copy__value')?.textContent).toBe('21');
    });

    mocks.statusHook.mockReturnValue({
      data: { status: 'completed', progress: 100 },
      isError: false,
    });
    fireEvent.change(input, { target: { value: 'rank(high)' } });
    await waitFor(() => expect(simBtn).toBeEnabled());

    mocks.taoAlpha.mockResolvedValueOnce({ id: 22 });
    mocks.taoRun.mockResolvedValueOnce({ id: 202, alpha_id: 22, status: 'pending', progress: 0 });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoRun).toHaveBeenCalledTimes(2);
    });
    expect(mocks.taoRun).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        alpha_id: 22,
      }),
    );
    await waitFor(() => {
      expect(document.querySelector('.alpha-id-copy__value')?.textContent).toBe('22');
    });
  });

  it('ô code rỗng thì nút Simulate bị khoá', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    const nut = screen.getByRole('button', { name: 'Simulate' });
    expect(nut).toBeDisabled();
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    expect(nut).toBeEnabled();
  });

  it('Submit Alpha và Check Submission khoá khi chưa có kết quả, chỉ mở khi hoàn tất VÀ IS gate pass', async () => {
    const { default: Page } = await import('./page');
    mocks.statusHook.mockReturnValue({
      data: { status: 'running', progress: 50 },
      isError: false,
    });
    const realResult = {
      simulation_id: 42,
      sharpe: 1.5,
      returns: 0.1,
      max_drawdown: -0.2,
      equity_curve: { dates: ['2020-01-01'], values: [100] },
      is_gate_pass: true,
    };
    mocks.resultHook.mockReturnValue({
      data: realResult,
      isError: false,
    });

    const { rerender } = render(<Page />);
    const submitBtn = screen.getByRole('button', { name: 'Submit Alpha' });
    const checkBtn = screen.getByRole('button', { name: 'Check Submission' });
    expect(submitBtn).toBeDisabled();
    expect(checkBtn).toBeDisabled();

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    expect(simBtn).toBeEnabled();
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoRun).toHaveBeenCalledOnce();
    });

    expect(submitBtn).toBeDisabled();
    expect(checkBtn).toBeDisabled();
    expect(screen.getByTestId('sim-progress')).toHaveTextContent('50%');
    expect(mocks.resultHook).not.toHaveBeenCalled();

    mocks.statusHook.mockReturnValue({
      data: { status: 'completed', progress: 100 },
      isError: false,
    });
    mocks.resultHook.mockReturnValue({
      data: realResult,
      isError: false,
    });

    rerender(<Page />);

    await waitFor(() => {
      expect(submitBtn).toBeEnabled();
      expect(checkBtn).toBeEnabled();
    });
  });

  it('hoàn tất nhưng IS gate FAIL: Submit Alpha/Check Submission vẫn khoá, badge hiện Needs Improvement', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 0.5,
        returns: 0.01,
        max_drawdown: -0.02,
        fitness_rating: 'Average',
        is_gate: [{ name: 'sharpe', status: 'FAIL', message: 'Sharpe below cutoff.' }],
        is_gate_pass: false,
        equity_curve: { dates: [], values: [] },
      },
      isError: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    expect(screen.getByRole('button', { name: 'Submit Alpha' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Check Submission' })).toBeDisabled();
    expect(screen.getByText('Needs Improvement')).toBeInTheDocument();
    expect(document.querySelector('.summary__status-button-icon--inferior')).toBeInTheDocument();
  });

  it('hoàn tất và IS gate PASS: Submit Alpha/Check Submission mở, badge hiện đúng fitness_rating', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 1.8,
        returns: 0.1,
        max_drawdown: -0.05,
        fitness_rating: 'Average',
        is_gate: [],
        is_gate_pass: true,
        equity_curve: { dates: [], values: [] },
      },
      isError: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    expect(screen.getByRole('button', { name: 'Submit Alpha' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Check Submission' })).toBeEnabled();
    expect(screen.getByText('Average')).toBeInTheDocument();
    expect(screen.queryByText('Needs Improvement')).not.toBeInTheDocument();
    expect(document.querySelector('.summary__status-button-icon--average')).toBeInTheDocument();
  });

  it('tab IS Summary hiện số THẬT từ kết quả simulate, không phải số viết cứng', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 2.71,
        returns: 0.0555,
        max_drawdown: -0.0199,
        turnover: 0.421,
        fitness: 3.14,
        margin: 0.0015,
        fitness_rating: 'strong',
        yearly_metrics: {
          '2022': { sharpe: 1.1, returns: 0.02, max_drawdown: -0.03 },
        },
        equity_curve: { dates: [], values: [] },
        daily_returns: { dates: [], values: [] },
      },
      isError: false,
    });

    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(screen.getByTitle('IS Summary'));

    expect(screen.getByText('2.71')).toBeInTheDocument();
    expect(screen.getByText('42.1%')).toBeInTheDocument();
    expect(screen.getByText('5.55%')).toBeInTheDocument();
    expect(screen.getByText('-1.99%')).toBeInTheDocument();
    expect(screen.getByText('3.14')).toBeInTheDocument();
    expect(screen.getByText('15.00 bps')).toBeInTheDocument();
    expect(screen.queryByText('1.82')).not.toBeInTheDocument();

    expect(screen.getByText('2022')).toBeInTheDocument();
    expect(screen.queryByText('2020')).not.toBeInTheDocument();
  });

  it('panel settings: đóng thì KHÔNG để lại gì trong DOM, bấm bánh răng thì mở', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    expect(screen.queryByTestId('settings-panel')).not.toBeInTheDocument();

    const banhRang = screen.getAllByTitle('Settings')[0];
    expect(banhRang).toBeEnabled();
    fireEvent.click(banhRang);
    expect(screen.getByTestId('settings-panel')).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Close'));
    expect(screen.queryByTestId('settings-panel')).not.toBeInTheDocument();
  });

  it('Show test period luôn vắng mặt khi CHƯA có kết quả -- kể cả khi đã cấu hình test period', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    expect(screen.queryByRole('button', { name: 'Show test period' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Check Submission' })).toBeInTheDocument();

    const settingsBtns = screen.getAllByRole('button', { name: 'Settings' });
    expect(settingsBtns[0]).toBeEnabled();
    fireEvent.click(settingsBtns[0]);
    const inputYears = screen.getByTestId('setting-test-period-years');
    fireEvent.change(inputYears, { target: { value: '2' } });
    const settingsPanel = screen.getByTestId('settings-panel');
    const applyBtn = within(settingsPanel).getByRole('button', { name: 'Apply' });
    expect(applyBtn).toBeEnabled();
    fireEvent.click(applyBtn);

    expect(screen.queryByRole('button', { name: 'Show test period' })).not.toBeInTheDocument();
    const checkSubmissionBtn = screen.getByRole('button', { name: 'Check Submission' });
    expect(checkSubmissionBtn).toBeDisabled();
  });

  it('tab 1 có lỗi thì không đè sang tab 2, quay lại tab 1 lỗi vẫn còn', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);

    mocks.taoRun.mockRejectedValueOnce(new Error('Syntax error in alpha formula'));
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'invalid_syntax(' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(screen.getByTestId('sim-error')).toHaveTextContent('Syntax error in alpha formula');
    });

    const cloneBtn = screen.getByRole('button', { name: 'Clone this Alpha in a new tab' });
    fireEvent.click(cloneBtn);

    await waitFor(() => {
      expect(screen.queryByTestId('sim-error')).not.toBeInTheDocument();
      expect(screen.getByText('Simulate an alpha to view the results here.')).toBeInTheDocument();
    });

    const tab1Btn = screen.getByRole('button', { name: /Simulation 1/ });
    fireEvent.click(tab1Btn);

    await waitFor(() => {
      expect(screen.getByTestId('sim-error')).toHaveTextContent('Syntax error in alpha formula');
    });
  });

  it('bấm Simulate khi createAlphaMutation chưa resolve thì panel không rỗng và nút Simulate bị khoá', async () => {
    const { default: Page } = await import('./page');
    mocks.taoAlpha.mockReturnValueOnce(new Promise(() => {}));
    render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    expect(simBtn).toBeEnabled();
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
      expect(screen.getByText(/Simulations usually take a few minutes or more/)).toBeInTheDocument();
      expect(simBtn).toBeDisabled();
    });
  });

  it('mỗi tab một bộ settings: đổi decay ở Tab 2 không làm đổi settings gửi đi của Tab 1', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });

    const apply = async (decay: string) => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0]);
      fireEvent.change(screen.getByTestId('setting-decay'), { target: { value: decay } });
      fireEvent.click(within(screen.getByTestId('settings-panel')).getByRole('button', { name: 'Apply' }));
    };

    await apply('5');
    fireEvent.click(screen.getByRole('button', { name: 'Clone this Alpha in a new tab' }));
    await apply('9');

    fireEvent.click(screen.getByRole('button', { name: /Simulation 1/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoAlpha).toHaveBeenCalledTimes(1));
    expect(mocks.taoAlpha).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ settings: expect.objectContaining({ decay: 5 }) }),
    );
  });

  it('Apply chỉ đổi tab hiện tại; Save as Default mới làm mặc định cho tab mới', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'rank(close)' } });

    const openAndSet = (decay: string, btn: 'Apply' | 'Save as Default') => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0]);
      fireEvent.change(screen.getByTestId('setting-decay'), { target: { value: decay } });
      fireEvent.click(within(screen.getByTestId('settings-panel')).getByRole('button', { name: btn }));
    };
    const simulateNewTab = async (nth: number) => {
      fireEvent.click(screen.getByTitle('Add tab'));
      fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'rank(close)' } });
      fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
      await waitFor(() => expect(mocks.taoAlpha).toHaveBeenCalledTimes(nth));
      return mocks.taoAlpha.mock.calls[nth - 1][0].settings.decay;
    };

    openAndSet('5', 'Apply');
    expect(await simulateNewTab(1)).toBe(0);

    openAndSet('7', 'Save as Default');
    expect(await simulateNewTab(2)).toBe(7);
  });

  it('mỗi tab một alpha: Tab 1 tạo alpha, sang Tab 2 bấm Simulate sẽ tạo alpha mới chứ không cập nhật alpha cũ', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoAlpha).toHaveBeenCalledTimes(1);
    });

    const cloneBtn = screen.getByRole('button', { name: 'Clone this Alpha in a new tab' });
    fireEvent.click(cloneBtn);

    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoAlpha).toHaveBeenCalledTimes(2);
      expect(mocks.capNhatAlpha).not.toHaveBeenCalled();
    });
  });

  it('Tab 1 đang chạy (dangKhoiChay true), chuyển sang Tab 2 thì Tab 2 hiện câu mời rỗng chứ không hiện tiến độ', async () => {
    const { default: Page } = await import('./page');
    mocks.taoAlpha.mockReturnValueOnce(new Promise(() => {}));
    render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(screen.queryByText('Simulate an alpha to view the results here.')).not.toBeInTheDocument();
    });

    const cloneBtn = screen.getByRole('button', { name: 'Clone this Alpha in a new tab' });
    fireEvent.click(cloneBtn);

    expect(screen.getByText('Simulate an alpha to view the results here.')).toBeInTheDocument();
    expect(screen.queryByTestId('sim-progress')).not.toBeInTheDocument();
    expect(screen.queryByText(/Simulations usually take a few minutes or more/)).not.toBeInTheDocument();
  });

  it('#alphas-chart có header đúng DOM thật: tiêu đề Chart + dropdown (chỉ sau khi có kết quả)', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);

    const chartBoxRong = document.getElementById('alphas-chart')!;
    expect(chartBoxRong).toHaveClass('alphas-details-content__box');
    expect(within(chartBoxRong as HTMLElement).queryByText('Chart')).not.toBeInTheDocument();
    expect(chartBoxRong.querySelector('.chart__dropdown')).not.toBeInTheDocument();

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
      },
      isError: false,
    });
    rerender(<Page />);

    const chartBox = document.getElementById('alphas-chart')!;
    await waitFor(() => {
      expect(within(chartBox as HTMLElement).getByText('Chart')).toBeInTheDocument();
    });
    expect(chartBox).toHaveClass('alphas-details-content__box');

    const dropdown = chartBox.querySelector('.chart__dropdown')!;
    expect(dropdown).toBeInTheDocument();
    expect(dropdown).toHaveAttribute('aria-expanded', 'false');
    expect(dropdown.querySelector('.divider.text')).toHaveTextContent('PnL');
    expect(chartBox.querySelector('.chart__zoom-out')).toBeInTheDocument();

    const menu = dropdown.querySelector('.menu.transition')!;
    expect(menu).not.toHaveClass('visible');

    fireEvent.click(dropdown);
    expect(dropdown).toHaveAttribute('aria-expanded', 'true');
    expect(menu).toHaveClass('visible');

    const perfItem = within(menu as HTMLElement).getByText('Performance').closest('.item');
    expect(perfItem).toHaveClass('disabled');

    const sharpeItem = within(menu as HTMLElement).getByText('Sharpe');
    fireEvent.click(sharpeItem);

    expect(dropdown).toHaveAttribute('aria-expanded', 'false');
    expect(menu).not.toHaveClass('visible');
    expect(dropdown.querySelector('.divider.text')).toHaveTextContent('Sharpe');
  });

  it('rail 5 nút nằm trong .alphas-details__actions-list, nút gear là ANH EM ngoài list', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    const simBtn = screen.getByRole('button', { name: 'Simulate' });
    fireEvent.click(simBtn);

    await waitFor(() => {
      expect(mocks.taoRun).toHaveBeenCalledOnce();
    });

    mocks.statusHook.mockReturnValue({
      data: { status: 'completed', progress: 100 },
      isError: false,
    });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 2.71,
        returns: 0.0555,
        max_drawdown: -0.0199,
        turnover: 0.421,
        fitness: 3.14,
        margin: 0.09,
        fitness_rating: 'strong',
        yearly_metrics: {},
        equity_curve: { dates: [], values: [] },
        daily_returns: { dates: [], values: [] },
      },
      isError: false,
    });

    rerender(<Page />);

    await waitFor(() => {
      expect(document.querySelector('.alphas-details__actions-list')).toBeInTheDocument();
    });

    const list = document.querySelector('.alphas-details__actions-list')!;
    expect(list).toBeInTheDocument();
    expect(list.querySelectorAll('button.alphas-details__actions-item')).toHaveLength(5);
    const gear = document.querySelector('.alphas-details__action-settings')!;
    expect(list.contains(gear)).toBe(false);
    expect(gear.parentElement).toBe(list.parentElement);
  });

  it('Customize menu là ANH EM của #alphas-properties, không lồng bên trong', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    const properties = document.getElementById('alphas-properties')!;
    const customize = document.getElementById('block-customize')!;
    expect(properties.contains(customize)).toBe(false);
    expect(properties.parentElement).toBe(customize.parentElement);
  });

  it('Gear Customize toggle panel trượt ngang thật (class --active) chứ không chỉ cuộn-tới', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 2.71,
        returns: 0.0555,
        max_drawdown: -0.0199,
        turnover: 0.421,
        fitness: 3.14,
        margin: 0.09,
        fitness_rating: 'strong',
        yearly_metrics: {},
        equity_curve: { dates: [], values: [] },
        daily_returns: { dates: [], values: [] },
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.querySelector('.alphas-details__action-settings')).toBeInTheDocument();
    });

    const panel = document.getElementById('block-customize')!;
    expect(panel).not.toHaveClass('alphas-details-sections__settings--active');

    const gear = document.querySelector('.alphas-details__action-settings')!;
    expect(gear).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(gear);
    expect(panel).toHaveClass('alphas-details-sections__settings--active');
    expect(gear).toHaveAttribute('aria-expanded', 'true');

    fireEvent.click(gear);
    expect(panel).not.toHaveClass('alphas-details-sections__settings--active');
    expect(gear).toHaveAttribute('aria-expanded', 'false');
  });

  it('Bấm icon rail khác (Chart/Summary/...) lúc panel Customize đang mở PHẢI tự đóng panel', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 2.71,
        returns: 0.0555,
        max_drawdown: -0.0199,
        turnover: 0.421,
        fitness: 3.14,
        margin: 0.09,
        fitness_rating: 'strong',
        yearly_metrics: {},
        equity_curve: { dates: [], values: [] },
        daily_returns: { dates: [], values: [] },
      },
      isError: false,
    });
    rerender(<Page />);

    const gear = await screen.findByTitle('Customize Alpha Details Menu');
    fireEvent.click(gear);
    const panel = document.getElementById('block-customize')!;
    expect(panel).toHaveClass('alphas-details-sections__settings--active');

    const chartBtn = document.querySelector('.alphas-details__actions-item--chart')!;
    fireEvent.click(chartBtn);
    expect(panel).not.toHaveClass('alphas-details-sections__settings--active');
  });

  it('Customize menu có đúng 6 mục kéo-thả được (đúng key/class thật), Reset trả về thứ tự mặc định', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 2.71,
        returns: 0.0555,
        max_drawdown: -0.0199,
        turnover: 0.421,
        fitness: 3.14,
        margin: 0.09,
        fitness_rating: 'strong',
        yearly_metrics: {},
        equity_curve: { dates: [], values: [] },
        daily_returns: { dates: [], values: [] },
      },
      isError: false,
    });
    rerender(<Page />);

    const gear = await screen.findByTitle('Customize Alpha Details Menu');
    fireEvent.click(gear);

    const sortable = document.querySelector('.alphas-details-sections__settings-sortable')!;
    const suffixesMacDinh = ['chart', 'summary', 'correlation', 'testingStatus', 'performanceComparison', 'properties'];
    const items = sortable.querySelectorAll('.alphas-details-sections__settings-sortable-item');
    expect(items).toHaveLength(6);
    items.forEach((item, i) => {
      expect(item).toHaveClass(`alphas-details-sections__settings-sortable-item--${suffixesMacDinh[i]}`);
      expect(item).toHaveAttribute('tabindex', '0');
    });

    const panel = screen.getByTestId('customize-menu-panel');
    const resetBtn = within(panel).getByRole('button', { name: 'Reset' });
    fireEvent.click(resetBtn);
    const itemsSauReset = document.querySelectorAll('.alphas-details-sections__settings-sortable-item');
    itemsSauReset.forEach((item, i) => {
      expect(item).toHaveClass(`alphas-details-sections__settings-sortable-item--${suffixesMacDinh[i]}`);
    });
  });

  it('Thứ tự Customize NỐI THẬT xuống style.order của 5 khối kết quả (đọc từ localStorage lúc mount)', async () => {
    localStorage.setItem(
      'alpha.simulate.customizeMenuOrder',
      JSON.stringify(['properties', 'testingStatus', 'correlation', 'summary', 'performanceComparison', 'chart'])
    );

    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);

    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 2.71,
        returns: 0.0555,
        max_drawdown: -0.0199,
        turnover: 0.421,
        fitness: 3.14,
        margin: 0.09,
        fitness_rating: 'strong',
        yearly_metrics: {},
        equity_curve: { dates: [], values: [] },
        daily_returns: { dates: [], values: [] },
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.getElementById('alphas-properties')).toBeInTheDocument();
    });

    expect(document.getElementById('alphas-properties')).toHaveStyle({ order: '1' });
    expect(document.getElementById('alphas-testingStatus')).toHaveStyle({ order: '2' });
    expect(document.getElementById('alphas-correlation')).toHaveStyle({ order: '3' });
    expect(document.getElementById('alphas-summary')).toHaveStyle({ order: '4' });
    expect(document.getElementById('alphas-chart')).toHaveStyle({ order: '6' });

    const gear = screen.getByTitle('Customize Alpha Details Menu');
    fireEvent.click(gear);
    const resetBtn2 = within(screen.getByTestId('customize-menu-panel')).getByRole('button', { name: 'Reset' });
    fireEvent.click(resetBtn2);
    await waitFor(() => {
      expect(document.getElementById('alphas-chart')).toHaveStyle({ order: '1' });
    });
    expect(JSON.parse(localStorage.getItem('alpha.simulate.customizeMenuOrder')!)).toEqual([
      'chart', 'summary', 'correlation', 'testingStatus', 'performanceComparison', 'properties',
    ]);
  });

  it('có test period, CHƯA bấm Show: rail chỉ 3 nút, Correlation/TestingStatus vắng mặt, chỉ TRAIN available', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0]);
    const yearsInput = screen.getByTestId('setting-test-period-years');
    fireEvent.change(yearsInput, { target: { value: '2' } });
    fireEvent.click(within(screen.getByTestId('settings-panel')).getByRole('button', { name: 'Apply' }));

    const simBtn = screen.getAllByRole('button', { name: 'Simulate' })[0];
    fireEvent.click(simBtn);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        train_test_metrics: { train: { sharpe: 2.0 }, test: { sharpe: 1.5 } },
        is_gate: [], is_gate_pass: true,
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.querySelector('.alphas-details__actions-item--correlation')).not.toBeInTheDocument();
      expect(document.querySelector('.alphas-details__actions-item--testingStatus')).not.toBeInTheDocument();
      expect(document.getElementById('alphas-correlation')).not.toBeInTheDocument();
      expect(document.getElementById('alphas-testingStatus')).not.toBeInTheDocument();
    });
    const trainBtn = screen.getByRole('button', { name: 'TRAIN' });
    const testBtn = screen.getByRole('button', { name: 'TEST' });
    expect(trainBtn).toHaveClass('summary__stage-item-btn--active');
    expect(testBtn).toHaveClass('summary__stage-item-btn--unavailable');
  });

  it('bấm Show test period thì rail đủ 5 nút, Correlation/TestingStatus xuất hiện, tab nhảy sang TEST', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0]);
    fireEvent.change(screen.getByTestId('setting-test-period-years'), { target: { value: '2' } });
    fireEvent.click(within(screen.getByTestId('settings-panel')).getByRole('button', { name: 'Apply' }));
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        train_test_metrics: { train: { sharpe: 2.0 }, test: { sharpe: 1.5 } },
        is_gate: [], is_gate_pass: true,
      },
      isError: false,
    });
    rerender(<Page />);
    await waitFor(() => expect(screen.getAllByRole('button', { name: 'Show test period' })).toHaveLength(2));
    expect(screen.queryByRole('button', { name: 'Check Submission' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Submit Alpha' })).toBeDisabled();

    fireEvent.click(screen.getAllByRole('button', { name: 'Show test period' })[0]);

    await waitFor(() => {
      expect(document.querySelector('.alphas-details__actions-item--correlation')).toBeInTheDocument();
      expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Hide test period' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Check Submission' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Submit Alpha' })).toBeEnabled();
    });
    expect(screen.getByRole('button', { name: 'TEST' })).toHaveClass('summary__stage-item-btn--active');
  });

  it('không có test period: chỉ tab IS + OS, không có TRAIN/TEST, Correlation/TestingStatus hiện luôn', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [], is_gate_pass: true,
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.getElementById('alphas-correlation')).toBeInTheDocument();
      expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument();
    });
    expect(screen.queryByRole('button', { name: 'TRAIN' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'TEST' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'IS' })).toHaveClass('summary__stage-item-btn--active');
    expect(screen.getByRole('button', { name: 'OS' })).toHaveClass('summary__stage-item-btn--unavailable');
  });

  it('cảnh báo đơn vị: thanh cam dưới editor, nhóm WARNING giữa FAIL và PENDING, dấu tab cam, Submit không bị chặn', async () => {
    const msg = 'Incompatible unit for input of "subtract" at index 1, expected "Unit[CSPrice:1]", found "Unit[CSPrice:1,CSShare:1]"';
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'close - volume' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [{ name: 'Sharpe', status: 'PASS', message: 'Sharpe of 2.71 is above cutoff of 1.25.' }],
        is_gate_pass: true,
        unit_warnings: [{ code: 'UNIT_MISMATCH', severity: 'warning', message: msg }],
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => expect(screen.getByTestId('unit-warning-banner')).toHaveTextContent(msg));
    expect(screen.getByTestId('unit-warning-banner')).toHaveClass('flash-messages--warning');
    const titles = Array.from(document.querySelectorAll('.sumary__testing-checks-title')).map((e) => e.textContent);
    expect(titles).toEqual(['1 PASS', '1 WARNING']);
    expect(document.querySelector('.editor-tabs__tab-dot--warning')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Submit Alpha' })).toBeEnabled();

    fireEvent.click(screen.getByRole('button', { name: 'Close unit warning' }));
    expect(screen.queryByTestId('unit-warning-banner')).not.toBeInTheDocument();
    expect(screen.getByText('1 WARNING')).toBeInTheDocument();
  });

  it('alpha sạch đơn vị: không thanh cam, không nhóm WARNING, vẫn hiện "Chưa có IS gate check" khi is_gate rỗng', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [], is_gate_pass: true, unit_warnings: [],
      },
      isError: false,
    });
    rerender(<Page />);
    await waitFor(() => expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument());
    expect(screen.queryByTestId('unit-warning-banner')).not.toBeInTheDocument();
    expect(document.querySelector('.sumary__testing-checks-WARNING')).not.toBeInTheDocument();
    expect(screen.getByText('Chưa có IS gate check nào cho lần chạy này.')).toBeInTheDocument();
    expect(document.querySelector('.editor-tabs__tab-dot--warning')).not.toBeInTheDocument();
  });

  it('IS Testing Status: nhóm ERROR hiển thị đúng thứ tự PASS, FAIL, WARNING, ERROR, PENDING và render thông điệp lỗi', async () => {
    const msg = 'Incompatible unit for input of "subtract" at index 1, expected "Unit[CSPrice:1]", found "Unit[CSPrice:1,CSShare:1]"';
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'close * 0' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 0, returns: 0, max_drawdown: 0,
        turnover: 0, fitness: 0, margin: 0, fitness_rating: 'unrated',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [
          { name: 'Sharpe', status: 'PASS', message: 'Sharpe of 1.50 is above cutoff of 1.25.' },
          { name: 'Turnover', status: 'FAIL', message: 'Turnover of 0.00 is below cutoff of 0.01.' },
          { name: 'Fitness', status: 'ERROR', message: 'Fitness check error.' },
          { name: 'Sub-universe Sharpe', status: 'ERROR', message: 'Sub-universe universe Sharpe check error.' },
          { name: 'Self-correlation', status: 'PENDING', message: 'Self-correlation pending submission check.' },
        ],
        is_gate_pass: false,
        unit_warnings: [{ code: 'UNIT_MISMATCH', severity: 'warning', message: msg }],
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument());
    const titles = Array.from(document.querySelectorAll('.sumary__testing-checks-title')).map((e) => e.textContent);
    expect(titles).toEqual(['1 PASS', '1 FAIL', '1 WARNING', '2 ERROR', '1 PENDING']);
    const errorList = document.querySelector('.sumary__testing-checks-ERROR-list');
    expect(errorList).toBeInTheDocument();
    expect(errorList).toHaveTextContent('Fitness check error.');
    expect(errorList).toHaveTextContent('Sub-universe universe Sharpe check error.');
  });

  it('alpha sạch đơn vị: không có ERROR thì không render phần tử .sumary__testing-checks-ERROR', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [{ name: 'Sharpe', status: 'PASS', message: 'Sharpe of 2.71 is above cutoff of 1.25.' }],
        is_gate_pass: true,
        unit_warnings: [],
      },
      isError: false,
    });
    rerender(<Page />);
    await waitFor(() => expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument());
    const titles = Array.from(document.querySelectorAll('.sumary__testing-checks-title')).map((e) => e.textContent);
    expect(titles).toEqual(['1 PASS']);
    expect(document.querySelector('.sumary__testing-checks-ERROR')).not.toBeInTheDocument();
  });

  it('IS Testing Status: khi activeBackendSimId đổi sang run khác, mọi nhóm mở tự đóng lại (rule 6 spec 2026-10-05)', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    mocks.taoRun.mockResolvedValueOnce({ id: 42, status: 'pending', progress: 0 });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledTimes(1));

    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [{ name: 'Sharpe', status: 'PASS', message: 'Sharpe of 2.71 is above cutoff of 1.25.' }],
        is_gate_pass: true,
        unit_warnings: [],
      },
      isError: false,
    });
    rerender(<Page />);
    await waitFor(() => expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument());

    const passTitle = screen.getByText('1 PASS').closest('.title')!;
    const passContent = passTitle.parentElement!.querySelector('.content')!;
    expect(passTitle).not.toHaveClass('active');
    expect(passContent).not.toHaveClass('active');

    fireEvent.click(passTitle);
    expect(passTitle).toHaveClass('active');
    expect(passContent).toHaveClass('active');

    mocks.taoRun.mockResolvedValueOnce({ id: 43, status: 'pending', progress: 0 });
    fireEvent.change(input, { target: { value: 'rank(open)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledTimes(2));

    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 43, sharpe: 2.5, returns: 0.05, max_drawdown: -0.02,
        turnover: 0.4, fitness: 3.0, margin: 0.08, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [{ name: 'Sharpe', status: 'PASS', message: 'Sharpe of 2.50 is above cutoff of 1.25.' }],
        is_gate_pass: true,
        unit_warnings: [],
      },
      isError: false,
    });
    rerender(<Page />);
    await waitFor(() => expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument());

    const allTitles = document.querySelectorAll('.sumary__testing-checks-title');
    expect(allTitles.length).toBeGreaterThan(0);
    allTitles.forEach((t) => expect(t).not.toHaveClass('active'));

    const allContents = document.querySelectorAll('.sumary__testing-checks .content');
    expect(allContents.length).toBeGreaterThan(0);
    allContents.forEach((c) => expect(c).not.toHaveClass('active'));

    const newPassTitle = screen.getByText('1 PASS').closest('.title')!;
    const newPassContent = newPassTitle.parentElement!.querySelector('.content')!;
    fireEvent.click(newPassTitle);
    expect(newPassTitle).toHaveClass('active');
    expect(newPassContent).toHaveClass('active');
  });

  it('accordion Correlation/Testing Status: đóng mặc định, bấm mũi tên/tiêu đề thì mở (đúng CSS thật .ui.accordion .active.content)', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [
          { name: 'sharpe', status: 'FAIL', message: 'Sharpe below cutoff.' },
        ],
        is_gate_pass: false,
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument();
    });

    const correlationTitle = document.querySelector('.correlation__content-status')!;
    const correlationContent = document.querySelector('.correlation__content > .content')!;
    expect(correlationTitle).not.toHaveClass('active');
    expect(correlationContent).not.toHaveClass('active');
    expect(document.querySelector('.correlation__content-status-arrow--down')).toBeInTheDocument();
    fireEvent.click(correlationTitle);
    expect(correlationTitle).not.toHaveClass('active');
    expect(correlationContent).not.toHaveClass('active');
    fireEvent.click(document.querySelector('.correlation__content-status-arrow')!);
    expect(correlationTitle).toHaveClass('active');
    expect(correlationContent).toHaveClass('active');
    expect(document.querySelector('.correlation__content-status-arrow--up')).toBeInTheDocument();

    const failTitle = screen.getByText('1 FAIL').closest('.title')!;
    const failContent = failTitle.parentElement!.querySelector('.content')!;
    expect(failTitle).not.toHaveClass('active');
    expect(failContent).not.toHaveClass('active');
    expect(screen.getByText('Sharpe below cutoff.')).toBeInTheDocument();
    fireEvent.click(failTitle);
    expect(failTitle).toHaveClass('active');
    expect(failContent).toHaveClass('active');
  });

  it('Aggregate Data/bảng năm: mặc định mở, CHỈ bấm mũi tên mới đóng lại -- bấm hàng Sharpe/Margin/... không đóng (đúng DOM thật dán từ trang sống)', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: { '2022': { sharpe: 1.1 } },
        equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [], is_gate_pass: true,
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.getElementById('alphas-summary')).toBeInTheDocument();
    });
    const metricsTitle = document.querySelector('.sumary__metrics')!.parentElement!;
    const tableContent = metricsTitle.nextElementSibling!;
    expect(metricsTitle).toHaveClass('active');
    expect(tableContent).toHaveClass('active');
    expect(document.querySelector('.summary__metrics-arrow--up')).toBeInTheDocument();

    fireEvent.click(document.querySelector('.sumary__metrics')!);
    expect(metricsTitle).toHaveClass('active');
    expect(tableContent).toHaveClass('active');

    fireEvent.click(document.querySelector('.summary__metrics-arrow')!);
    expect(metricsTitle).not.toHaveClass('active');
    expect(tableContent).not.toHaveClass('active');
    expect(document.querySelector('.summary__metrics-arrow--down')).toBeInTheDocument();
  });

  it('bảng năm ẩn hàng TEST (N năm cuối) khi chưa reveal, hiện khi bấm Show test period', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Settings' })[0]);
    fireEvent.change(screen.getByTestId('setting-test-period-years'), { target: { value: '1' } });
    fireEvent.click(within(screen.getByTestId('settings-panel')).getByRole('button', { name: 'Apply' }));
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {
          '2022': { sharpe: 1.1 },
          '2023': { sharpe: 0.9 },
        },
        equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [], is_gate_pass: true,
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.getElementById('alphas-summary')).toBeInTheDocument();
    });
    expect(screen.getByText('2022')).toBeInTheDocument();
    expect(screen.queryByText('2023')).not.toBeInTheDocument();
    expect(document.querySelector('.stage-TRAIN')).toBeInTheDocument();
    expect(document.querySelector('.stage-TEST')).not.toBeInTheDocument();

    fireEvent.click(screen.getAllByRole('button', { name: 'Show test period' })[0]);

    await waitFor(() => {
      expect(screen.getByText('2023')).toBeInTheDocument();
    });
    expect(document.querySelector('.stage-TEST')).toBeInTheDocument();
  });

  it('message IS gate làm tròn 2 chữ số + in đậm số, FAIL thì tên tiêu chí thành link "how to improve"', async () => {
    const { default: Page } = await import('./page');
    const { rerender } = render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Simulate' })[0]);
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalled());
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 2.71, returns: 0.0555, max_drawdown: -0.0199,
        turnover: 0.421, fitness: 3.14, margin: 0.09, fitness_rating: 'strong',
        yearly_metrics: {}, equity_curve: { dates: [], values: [] }, daily_returns: { dates: [], values: [] },
        is_gate: [
          { name: 'Sharpe', status: 'FAIL', message: 'Sharpe of -0.4706395377476618 is below cutoff of 1.25.' },
          { name: 'Turnover (lower bound)', status: 'PASS', message: 'Turnover (lower bound) of 0.731637519872814 is above cutoff of 0.01.' },
        ],
        is_gate_pass: false,
      },
      isError: false,
    });
    rerender(<Page />);

    await waitFor(() => {
      expect(document.getElementById('alphas-testingStatus')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('1 FAIL').closest('.title')!);
    fireEvent.click(screen.getByText('1 PASS').closest('.title')!);

    expect(screen.getByText('-0.47')).toBeInTheDocument();
    expect(screen.getByText('-0.47').tagName).toBe('STRONG');
    expect(screen.getByText('1.25')).toBeInTheDocument();
    const sharpeLink = screen.getByRole('link', { name: 'Sharpe' });
    expect(sharpeLink).toHaveAttribute('href', 'https://support.worldquantbrain.com/hc/en-us/articles/20251383456663');
    expect(screen.queryByRole('link', { name: 'Turnover (lower bound)' })).not.toBeInTheDocument();
  });

  describe('Checkbox Code/Results (Learn/Data ẩn) -- công tắc tab thật, luôn 1-2 tab mở', () => {
    it('mặc định: Code + Results mở, checked; Learn/Data chưa checked', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      expect(screen.getByRole('checkbox', { name: 'Code' })).toHaveAttribute('aria-checked', 'true');
      expect(screen.getByRole('checkbox', { name: 'Results' })).toHaveAttribute('aria-checked', 'true');
      expect(hiddenCheckbox('Learn')).toHaveAttribute('aria-checked', 'false');
      expect(hiddenCheckbox('Data')).toHaveAttribute('aria-checked', 'false');
    });

    it('bấm Learn khi Code+Results đang mở: Results (tab BÊN PHẢI) bị thay, Code (bên trái) giữ nguyên, Learn hiện nội dung thật', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      fireEvent.click(hiddenCheckbox('Learn'));

      expect(screen.getByRole('checkbox', { name: 'Code' })).toHaveAttribute('aria-checked', 'true');
      expect(screen.getByRole('checkbox', { name: 'Results' })).toHaveAttribute('aria-checked', 'false');
      expect(hiddenCheckbox('Learn')).toHaveAttribute('aria-checked', 'true');
      expect(screen.getByText('What do you want to learn today?')).toBeInTheDocument();
      expect(document.querySelector('.editor-code')).toBeInTheDocument();
    });

    it('bấm Data khi Code+Learn đang mở (Learn đang ở slot phải): Data thay Learn, Code vẫn giữ nguyên', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      fireEvent.click(hiddenCheckbox('Learn'));
      fireEvent.click(hiddenCheckbox('Data'));

      expect(screen.getByRole('checkbox', { name: 'Code' })).toHaveAttribute('aria-checked', 'true');
      expect(hiddenCheckbox('Learn')).toHaveAttribute('aria-checked', 'false');
      expect(hiddenCheckbox('Data')).toHaveAttribute('aria-checked', 'true');
      expect(document.querySelector('.editor-code')).toBeInTheDocument();
      expect(screen.getByText('What data do you want to find?')).toBeInTheDocument();
    });

    it('đóng tab TRÁI (Code) khi còn tab phải (Results): Results LÊN thay chỗ trái, chỉ còn 1 tab mở', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      fireEvent.click(screen.getByRole('checkbox', { name: 'Code' }));

      expect(screen.getByRole('checkbox', { name: 'Code' })).toHaveAttribute('aria-checked', 'false');
      expect(screen.getByRole('checkbox', { name: 'Results' })).toHaveAttribute('aria-checked', 'true');
      fireEvent.click(screen.getByRole('checkbox', { name: 'Results' }));
      expect(screen.getByRole('checkbox', { name: 'Results' })).toHaveAttribute('aria-checked', 'true');
    });

    it('bấm Data khi Code+Results đang mở: Data hiện nội dung Data Explorer thật', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      fireEvent.click(hiddenCheckbox('Data'));
      expect(screen.getByText('What data do you want to find?')).toBeInTheDocument();
    });

    it('không thể đóng tab cuối cùng -- chỉ còn 1 tab mở thì bấm lại vẫn còn mở', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      fireEvent.click(screen.getByRole('checkbox', { name: 'Results' }));
      expect(screen.getByRole('checkbox', { name: 'Code' })).toHaveAttribute('aria-checked', 'true');
      expect(screen.getByRole('checkbox', { name: 'Results' })).toHaveAttribute('aria-checked', 'false');
      fireEvent.click(screen.getByRole('checkbox', { name: 'Code' }));
      expect(screen.getByRole('checkbox', { name: 'Code' })).toHaveAttribute('aria-checked', 'true');
    });

    it('nút Code/Results ở top-bar TRÁI đồng bộ với checkbox top-bar PHẢI (cùng 1 state)', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      const nutCodeTrai = screen.getByRole('button', { name: 'Code' });
      fireEvent.click(nutCodeTrai);
      expect(screen.getByRole('checkbox', { name: 'Code' })).toHaveAttribute('aria-checked', 'false');
      expect(screen.getByRole('checkbox', { name: 'Results' })).toHaveAttribute('aria-checked', 'true');
    });

    it('LUÔN bấm được (không khoá theo trạng thái editor) và chèn 1 công thức mẫu thật vào ô code khi bấm', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      const nut = screen.getByRole('button', { name: 'Example' });
      expect(nut).toBeEnabled();

      const input = screen.getAllByRole('textbox')[0];
      expect(input).toHaveValue('');
      fireEvent.click(nut);
      expect((input as HTMLTextAreaElement).value).toContain('HYPOTHESIS:');
      expect((input as HTMLTextAreaElement).value).toContain('IMPLEMENTATION:');
    });

    it('nếu code hiện có CHƯA từng simulate thì hỏi xác nhận trước khi ghi đè (DOM thật dán 2026-09-07)', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      const input = screen.getAllByRole('textbox')[0];
      fireEvent.change(input, { target: { value: 'rank(close)' } });

      fireEvent.click(screen.getByRole('button', { name: 'Example' }));
      expect(screen.getByRole('heading', { name: 'Are you sure you want to change the code?' })).toBeInTheDocument();
      expect(
        screen.getByText('The code in this tab has not been simulated yet or has been modified since it was last simulated.')
      ).toBeInTheDocument();
      expect(screen.getByText('You will lose any progress if you change the example.')).toBeInTheDocument();
      expect((input as HTMLTextAreaElement).value).toBe('rank(close)');

      fireEvent.click(screen.getByRole('button', { name: 'Change Example' }));
      expect((input as HTMLTextAreaElement).value).toContain('HYPOTHESIS:');
      expect(screen.queryByRole('heading', { name: 'Are you sure you want to change the code?' })).not.toBeInTheDocument();
    });

    it('bấm Cancel ở hộp thoại xác nhận thì giữ nguyên code cũ, không đổi', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      const input = screen.getAllByRole('textbox')[0];
      fireEvent.change(input, { target: { value: 'rank(close)' } });

      fireEvent.click(screen.getByRole('button', { name: 'Example' }));
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      expect((input as HTMLTextAreaElement).value).toBe('rank(close)');
      expect(screen.queryByRole('heading', { name: 'Are you sure you want to change the code?' })).not.toBeInTheDocument();
    });
  });

  describe('đóng tab', () => {
    it('tab RỖNG (chưa gõ code) đóng thẳng, không hỏi xác nhận', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      fireEvent.click(screen.getByTitle('Add tab'));
      expect(screen.getByText('Simulation 2')).toBeInTheDocument();

      const nutDong = screen.getAllByTitle('Close tab');
      fireEvent.click(nutDong[1]);
      expect(screen.queryByRole('heading', { name: 'Are you sure you want to close this tab?' })).not.toBeInTheDocument();
      expect(screen.queryByText('Simulation 2')).not.toBeInTheDocument();
    });

    it('tab CÓ code nhưng chưa simulate thì vẫn hỏi xác nhận trước khi đóng', async () => {
      const { default: Page } = await import('./page');
      render(<Page />);
      const input = screen.getAllByRole('textbox')[0];
      fireEvent.change(input, { target: { value: 'rank(close)' } });
      fireEvent.click(screen.getByTitle('Add tab'));

      const nutDong = screen.getAllByTitle('Close tab');
      fireEvent.click(nutDong[0]);
      expect(screen.getByRole('heading', { name: 'Are you sure you want to close this tab?' })).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: 'Close Tab' }));
      expect(screen.queryByText('Simulation 1')).not.toBeInTheDocument();
    });
  });

  it('bấm refresh gọi API commit=false, không hiện banner lỗi dù is_gate_pass false', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.8, returns: 0.1, max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PENDING', value: null, cutoff: 0.7, message: 'pending' }],
        is_gate_pass: false, equity_curve: { dates: [], values: [] },
      },
      isError: false,
    });
    mocks.triggerSelfCorrelation.mockReturnValue({
      mutate: vi.fn((_input, opts) => opts?.onSuccess?.({ request_id: 'req-1' })),
      isPending: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(document.querySelector('.correlation__content-status-time-refresh')!);

    expect(mocks.triggerSelfCorrelation().mutate).toHaveBeenCalledWith(
      { simulationId: 42, commit: false }, expect.anything(),
    );
    expect(screen.queryByText(/Cannot submit Alpha/)).not.toBeInTheDocument();
  });

  it('bấm RIÊNG Check Submission gọi API commit=true nhưng is_gate_pass false thì KHÔNG hiện banner Cannot submit Alpha', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 0.5, returns: 0.01, max_drawdown: -0.02,
        is_gate: [{ name: 'Self-correlation', status: 'FAIL', value: 0.9, cutoff: 0.7, message: 'above cutoff' }],
        is_gate_pass: false, equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-2',
      },
      isError: false,
    });
    mocks.triggerSelfCorrelation.mockReturnValue({
      mutate: vi.fn((_input, opts) => opts?.onSuccess?.({ request_id: 'req-2' })),
      isPending: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(screen.getByRole('button', { name: 'Check Submission' }));

    expect(mocks.triggerSelfCorrelation().mutate).toHaveBeenCalledWith(
      { simulationId: 42, commit: true }, expect.anything(),
    );
    expect(screen.queryByText(/Cannot submit Alpha/)).not.toBeInTheDocument();
  });

  it('bảng correlation render đúng cột từ self_correlation_correlated_alphas', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.4, returns: 0.11, max_drawdown: -0.05,
        is_gate: [], is_gate_pass: true, equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-3', self_correlation_max: 1.0, self_correlation_min: 1.0,
        self_correlation_correlated_alphas: [
          { alpha_id: 11, alpha_name: 'anonymous', universe: 'TOP1000', rho: 1.0,
            sharpe: 1.41, returns: 0.1139, turnover: 0.1888, fitness: 1.10, margin: 0.001206 },
        ],
      },
      isError: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    const tbody = document.querySelector('.correlation__table-content') as HTMLElement;
    expect(within(tbody).getByText('anonymous')).toBeInTheDocument();
    expect(within(tbody).getByText('TOP1000')).toBeInTheDocument();
    expect(within(tbody).getByText('1.41')).toBeInTheDocument();
  });

  it('bảng correlation hiện self-row của alpha đang xét (DOM thật correlation__table-self-row)', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.4, returns: 0.1145, max_drawdown: -0.05,
        is_gate: [], is_gate_pass: true, equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-9', self_correlation_max: 0.9511, self_correlation_min: 0.9511,
        self_correlation_correlated_alphas: [
          { alpha_id: 22, alpha_name: 'other-alpha', universe: 'TOP1000', rho: 0.9511,
            sharpe: 1.41, returns: 0.1139, turnover: 0.1888, fitness: 1.10, margin: 0.001206 },
        ],
      },
      isError: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    const selfRow = document.querySelector('.correlation__table-self-row');
    expect(selfRow).not.toBeNull();
    expect(within(selfRow as HTMLElement).getByText('anonymous')).toBeInTheDocument();
    expect(within(selfRow as HTMLElement).getByText('current')).toBeInTheDocument();
    expect(within(selfRow as HTMLElement).getByText('1.0000')).toBeInTheDocument();
    expect(within(selfRow as HTMLElement).getByText('1.40')).toBeInTheDocument();
    expect(document.querySelector('.correlation__table-white-row')).not.toBeNull();
  });

  it('nút refresh xoay (animate-spin) trong lúc đang gọi/poll self-correlation', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.4, returns: 0.11, max_drawdown: -0.05,
        is_gate: [], is_gate_pass: true, equity_curve: { dates: [], values: [] },
      },
      isError: false,
    });
    mocks.triggerSelfCorrelation.mockReturnValue({ mutate: vi.fn(), isPending: true });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    expect(document.querySelector('.correlation__content-status-time-refresh')).toHaveClass('animate-spin');
  });

  it('hiện đúng thời gian Last Run từ self_correlation_checked_at', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.4, returns: 0.11, max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PASS', value: 0.1, cutoff: 0.7, message: 'ok' }],
        is_gate_pass: true, equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-4', self_correlation_checked_at: '2026-09-13T03:38:00Z',
      },
      isError: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    const expected = `Last Run: ${formatDateTime(new Date('2026-09-13T03:38:00Z'), 'EEE, MM/dd/yyyy, h:mm a')}`;
    expect(screen.getByText(expected)).toBeInTheDocument();
  });

  it('Submit Alpha: self-correlation đã check (không PENDING) thì submit thẳng, không gọi lại self-correlation', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.8, returns: 0.1, max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PASS', value: 0.1, cutoff: 0.7, message: 'ok' }],
        is_gate_pass: true, equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-5', self_correlation_checked_at: '2026-09-13T03:38:00Z',
      },
      isError: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(screen.getByRole('button', { name: 'Submit Alpha' }));

    expect(mocks.triggerSelfCorrelation().mutate).not.toHaveBeenCalled();
    await waitFor(() => expect(mocks.submitAlpha().mutate).toHaveBeenCalledWith(7, expect.anything()));
  });

  it('Submit Alpha: self-correlation còn PENDING thì tự check (commit=true) trước rồi mới submit', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.8, returns: 0.1, max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PENDING', value: null, cutoff: 0.7, message: 'pending' }],
        is_gate_pass: true, equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-6',
      },
      isError: false,
    });
    mocks.triggerSelfCorrelation.mockReturnValue({
      mutate: vi.fn((_input, opts) => opts?.onSuccess?.({ request_id: 'req-6' })),
      isPending: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(screen.getByRole('button', { name: 'Submit Alpha' }));

    expect(mocks.triggerSelfCorrelation().mutate).toHaveBeenCalledWith(
      { simulationId: 42, commit: true }, expect.anything(),
    );
    await waitFor(() => expect(mocks.submitAlpha().mutate).toHaveBeenCalledWith(7, expect.anything()));
  });

  it('Submit Alpha: tự check ra FAIL thì hiện banner Cannot submit Alpha, KHÔNG submit; bấm X đóng được', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.8, returns: 0.1, max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PENDING', value: null, cutoff: 0.7, message: 'pending' }],
        is_gate_pass: true, equity_curve: { dates: [], values: [] },
      },
      isError: false,
    });
    mocks.triggerSelfCorrelation.mockReturnValue({
      mutate: vi.fn((_input, opts) => {
        mocks.resultHook.mockReturnValue({
          data: {
            simulation_id: 42, sharpe: 1.8, returns: 0.1, max_drawdown: -0.05,
            is_gate: [{ name: 'Self-correlation', status: 'FAIL', value: 0.9, cutoff: 0.7, message: 'above cutoff' }],
            is_gate_pass: false, equity_curve: { dates: [], values: [] },
            self_correlation_request_id: 'req-10',
          },
          isError: false,
        });
        opts?.onSuccess?.({ request_id: 'req-10' });
      }),
      isPending: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(screen.getByRole('button', { name: 'Submit Alpha' }));

    expect(mocks.triggerSelfCorrelation().mutate).toHaveBeenCalledWith(
      { simulationId: 42, commit: true }, expect.anything(),
    );
    expect(mocks.submitAlpha().mutate).not.toHaveBeenCalled();
    expect(await screen.findByText('Cannot submit Alpha: 1 test failed')).toBeInTheDocument();

    fireEvent.click(document.querySelector('.alphas__footer-messages .flash-messages__close')!);
    expect(screen.queryByText(/Cannot submit Alpha/)).not.toBeInTheDocument();
  });

  it('Submit Alpha thành công hiện flash message DOM thật, không phải toast', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42, sharpe: 1.8, returns: 0.1, max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PASS', value: 0.1, cutoff: 0.7, message: 'ok' }],
        is_gate_pass: true, equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-7', self_correlation_checked_at: '2026-09-13T03:38:00Z',
      },
      isError: false,
    });
    mocks.submitAlpha.mockReturnValue({
      mutate: vi.fn((_alphaId, opts) => opts?.onSuccess?.()),
      isPending: false,
    });
    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    expect(screen.queryByText('Alpha submitted successfully')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Submit Alpha' }));

    expect(await screen.findByText('Alpha submitted successfully')).toBeInTheDocument();
    expect(document.querySelector('.alphas__footer-messages .flash-messages--info')).not.toBeNull();
  });

  it('Submit Alpha trả 409 self_correlation_stale: tự chạy lại self-correlation commit=true rồi submit lại', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 1.8,
        returns: 0.1,
        max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PASS', value: 0.1, cutoff: 0.7, message: 'ok' }],
        is_gate_pass: true,
        equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-stale',
      },
      isError: false,
    });
    mocks.triggerSelfCorrelation.mockReturnValue({
      mutate: vi.fn((_input, opts) => opts?.onSuccess?.({ request_id: 'req-stale' })),
      isPending: false,
    });
    let submitCallCount = 0;
    mocks.submitAlpha.mockReturnValue({
      mutate: vi.fn((_alphaId, opts) => {
        submitCallCount++;
        if (submitCallCount === 1) {
          opts?.onError?.(new ApiError(409, 'Self-correlation stale', 'self_correlation_stale'));
        } else {
          opts?.onSuccess?.();
        }
      }),
      isPending: false,
    });

    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(screen.getByRole('button', { name: 'Submit Alpha' }));

    await waitFor(() => {
      expect(mocks.triggerSelfCorrelation().mutate).toHaveBeenCalledTimes(1);
    });
    expect(mocks.triggerSelfCorrelation().mutate).toHaveBeenCalledWith(
      { simulationId: 42, commit: true },
      expect.anything(),
    );

    await waitFor(() => {
      expect(mocks.submitAlpha().mutate).toHaveBeenCalledTimes(2);
    });
    expect(await screen.findByText('Alpha submitted successfully')).toBeInTheDocument();
  });

  it('Submit Alpha trả 409 mã khác: toast báo lỗi, KHÔNG tự chạy lại self-correlation hay submit', async () => {
    mocks.statusHook.mockReturnValue({ data: { status: 'completed', progress: 100 }, isError: false });
    mocks.resultHook.mockReturnValue({
      data: {
        simulation_id: 42,
        sharpe: 1.8,
        returns: 0.1,
        max_drawdown: -0.05,
        is_gate: [{ name: 'Self-correlation', status: 'PASS', value: 0.1, cutoff: 0.7, message: 'ok' }],
        is_gate_pass: true,
        equity_curve: { dates: [], values: [] },
        self_correlation_request_id: 'req-other',
      },
      isError: false,
    });
    mocks.triggerSelfCorrelation.mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
    });
    mocks.submitAlpha.mockReturnValue({
      mutate: vi.fn((_alphaId, opts) => {
        opts?.onError?.(new ApiError(409, 'Already submitted', 'already_submitted'));
      }),
      isPending: false,
    });

    const { default: Page } = await import('./page');
    render(<Page />);
    const input = screen.getAllByRole('textbox')[0];
    fireEvent.change(input, { target: { value: 'rank(close)' } });
    fireEvent.click(screen.getByRole('button', { name: 'Simulate' }));
    await waitFor(() => expect(mocks.taoRun).toHaveBeenCalledOnce());

    fireEvent.click(screen.getByRole('button', { name: 'Submit Alpha' }));

    await waitFor(() => {
      expect(mocks.submitAlpha().mutate).toHaveBeenCalledTimes(1);
    });
    expect(mocks.triggerSelfCorrelation().mutate).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledWith('Already submitted');
    expect(screen.queryByText('Alpha submitted successfully')).not.toBeInTheDocument();
  });

  it('sim mặc định có universe: "TOP3000" (spec 2026-10-16 §7)', async () => {
    const { taoSimulationMacDinh } = await import('./page');
    const defaultSim = taoSimulationMacDinh();
    expect(defaultSim.universe).toBe('TOP3000');
  });

  it('render Page lần đầu lưu tab mặc định với universe: "TOP3000"', async () => {
    const { default: Page } = await import('./page');
    render(<Page />);
    const saved = JSON.parse(sessionStorage.getItem('alpha.simulate.tabs') || '{}');
    expect(saved.simulations?.[0]?.universe).toBe('TOP3000');
  });
});



