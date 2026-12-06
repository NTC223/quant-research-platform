import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { delay, http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import PoolDagPage from './page';
import { server } from '@/test/handlers';
import { alphaPage, graphFor, nights, POOL_BASE, poolDagHandlers, summary, type PoolDagCalls } from '@/test/fixtures/pool-dag';
import { renderWithClient } from '@/test/render';

function renderPage(overrides: Parameters<typeof poolDagHandlers>[0] = {}) {
  server.use(...poolDagHandlers(overrides));
  return renderWithClient(<PoolDagPage />);
}

const node = (id: string) => document.querySelector(`[data-node-id="${id}"]`) as Element;

async function selectNode(id: string) {
  await waitFor(() => expect(node(id)).toBeInTheDocument());
  fireEvent.click(node(id));
}

afterEach(() => {
  vi.useRealTimers();
});

describe('trang Pool DAG', () => {
  it('groups alphas failed → waiting → pending → done và mặc định chọn alpha lỗi', async () => {
    const pending = { alpha_id: 20, name: 'alpha-chua', status: 'pending', node_count: 1, note: 'pending' };
    renderPage({ alphas: { items: [alphaPage.items[0], alphaPage.items[1], pending, alphaPage.items[3]], total: 4 } });

    const list = await screen.findByRole('region', { name: 'Alpha list' });
    await within(list).findByText('alpha-loi');
    const headings = within(list).getAllByRole('heading').map((h) => h.textContent);
    expect(headings).toEqual(['Failed (1)', 'Waiting for data (1)', 'Pending (1)', 'Done (1)']);

    const row = within(list).getByRole('button', { name: /alpha-loi/ });
    await waitFor(() => expect(row).toHaveAttribute('aria-pressed', 'true'));
    await waitFor(() => expect(node('n_rank')).toBeInTheDocument());
  });

  it('hides empty groups', async () => {
    renderPage();
    const list = await screen.findByRole('region', { name: 'Alpha list' });
    await within(list).findByText('alpha-loi');
    expect(within(list).queryByText(/Pending/)).not.toBeInTheDocument();
  });

  it('stat tiles use summary numbers', async () => {
    renderPage();
    const tiles = await screen.findByRole('region', { name: 'Night statistics' });
    await within(tiles).findByText('4');
    expect(within(tiles).getByText('1 failed, 2 waiting')).toBeInTheDocument();
    expect(within(tiles).getByText('batch 3 stopped, 4 nodes not run')).toBeInTheDocument();
    expect(within(tiles).getByText('50%')).toBeInTheDocument();
  });

  it('selecting a node shows error box and sharing alphas', async () => {
    renderPage();
    await selectNode('n_rank');
    const panel = screen.getByRole('region', { name: 'Details' });
    expect(await within(panel).findByText('ZeroDivisionError: chia 0')).toBeInTheDocument();
    expect(within(panel).getByText('alpha-loi')).toBeInTheDocument();
  });

  it('waiting node shows families and fields', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /alpha-cho-a/ }));
    await selectNode('n_wait');
    const panel = screen.getByRole('region', { name: 'Details' });
    expect(await within(panel).findByText(/fundamental/)).toBeInTheDocument();
    expect(within(panel).getByText(/net_income/)).toBeInTheDocument();
  });

  it('not_run node shows which batch stopped and at which node', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /alpha-cho-b/ }));
    await selectNode('n_notrun');
    const panel = screen.getByRole('region', { name: 'Details' });
    expect(await within(panel).findByText('Not run because batch 3 stopped at rank(x)')).toBeInTheDocument();
  });

  it('renders pending nodes', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /alpha-xong/ }));
    await waitFor(() => expect(node('n_pending')).toBeInTheDocument());
    expect(within(node('n_pending') as HTMLElement).getByText('pending')).toBeInTheDocument();
  });

  it('draw-with adds alpha up to 4 and marks shared nodes', async () => {
    renderPage();
    await selectNode('n_close');
    const panel = screen.getByRole('region', { name: 'Details' });
    await within(panel).findByText('alpha-them');

    const bar = screen.getByRole('region', { name: 'Drawing' });
    for (const [name, count] of [['alpha-cho-a', 2], ['alpha-cho-b', 3], ['alpha-xong', 4]] as const) {
      const row = within(panel).getByText(name).closest('li') as HTMLElement;
      fireEvent.click(within(row).getByRole('button', { name: 'Draw together' }));
      await waitFor(() => expect(within(bar).getAllByRole('button', { name: /^Remove / })).toHaveLength(count));
    }

    await waitFor(() => expect(node('n_pending')).toBeInTheDocument());
    expect(within(panel).queryByRole('button', { name: 'Draw together' })).not.toBeInTheDocument();
    expect(node('n_close')).toHaveAttribute('data-shared-by-shown', 'true');
    expect(node('n_rank')).toHaveAttribute('data-shared-by-shown', 'false');

    fireEvent.click(within(bar).getByRole('button', { name: 'Remove alpha-xong' }));
    await waitFor(() => expect(node('n_pending')).not.toBeInTheDocument());
    expect(await within(panel).findAllByRole('button', { name: 'Draw together' })).not.toHaveLength(0);
  });

  it('refetches every 30s only while night is open', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const calls: PoolDagCalls = { summary: 0 };
    renderPage({ calls });
    await screen.findByText('alpha-loi');
    await waitFor(() => expect(calls.summary).toBeGreaterThan(0));
    const before = calls.summary;

    await act(() => vi.advanceTimersByTimeAsync(30_000));
    await waitFor(() => expect(calls.summary).toBeGreaterThan(before));
  });

  it('does not refetch a closed night', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const calls: PoolDagCalls = { summary: 0 };
    renderPage({ calls, summary: { ...summary, state: 'closed' } });
    await screen.findByText('alpha-loi');
    await waitFor(() => expect(calls.summary).toBeGreaterThan(0));
    const before = calls.summary;

    await act(() => vi.advanceTimersByTimeAsync(90_000));
    expect(calls.summary).toBe(before);
  });

  it('keeps selection and zoom across refetch', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const calls: PoolDagCalls = { summary: 0 };
    renderPage({ calls });
    await selectNode('n_rank');
    const panel = screen.getByRole('region', { name: 'Details' });
    await within(panel).findByText('ZeroDivisionError: chia 0');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    const zoom = screen.getByTestId('dag-zoom').textContent;
    expect(zoom).not.toBe('100%');
    const before = calls.summary;

    await act(() => vi.advanceTimersByTimeAsync(30_000));
    await waitFor(() => expect(calls.summary).toBeGreaterThan(before));

    expect(screen.getByTestId('dag-zoom').textContent).toBe(zoom);
    expect(node('n_rank')).toHaveAttribute('data-selected', 'true');
    expect(within(panel).getByText('ZeroDivisionError: chia 0')).toBeInTheDocument();
  });

  it('full-graph button enabled only when merged_nodes <= 150', async () => {
    renderPage();
    const button = await screen.findByRole('button', { name: 'View all' });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    await waitFor(() => expect(node('n_pending')).toBeInTheDocument());
    expect(node('n_rank')).toBeInTheDocument();
  });

  it('full-graph button disabled over 150 nodes', async () => {
    renderPage({ summary: { ...summary, merged_nodes: 151 } });
    await screen.findByText('alpha-loi');
    await waitFor(() => expect(screen.getByRole('button', { name: 'View all' })).toBeDisabled());
  });

  it('shows empty state without nights', async () => {
    renderPage({ nights: [] });
    expect(await screen.findByText('No nights with data yet')).toBeInTheDocument();
  });

  it('changing night does not draw an alpha left over from the previous night', async () => {
    const other = nights[1].session_d;
    renderPage();
    server.use(
      http.get(`${POOL_BASE}/nights/${other}/alphas`, async () => {
        await delay(50);
        return HttpResponse.json({ items: [alphaPage.items[3]], total: 1 });
      }),
      http.get(`${POOL_BASE}/nights/${other}/graph`, ({ request }) => {
        const ids = new URL(request.url).searchParams.get('alpha_ids');
        return ids === '14' ? HttpResponse.json(graphFor([14])) : new HttpResponse(null, { status: 422 });
      })
    );
    await screen.findByText('alpha-loi');
    await waitFor(() => expect(node('n_rank')).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText('Select night'), { target: { value: other } });

    await waitFor(() => expect(node('n_pending')).toBeInTheDocument());
    expect(screen.queryByText(/Could not load the graph/)).not.toBeInTheDocument();
  });

  it('changing night resets the selected alpha', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /alpha-xong/ }));
    await waitFor(() => expect(node('n_pending')).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText('Select night'), { target: { value: nights[1].session_d } });

    await waitFor(() => expect(node('n_rank')).toBeInTheDocument());
    expect(node('n_pending')).not.toBeInTheDocument();
  });

});

describe('Pool DAG: lỗi của lô dừng', () => {
  it('shows the error of a stopped batch without selecting a node', async () => {
    renderPage();
    expect(await screen.findByText('Batch 3 stopped: ZeroDivisionError: chia 0')).toBeInTheDocument();
  });

  it('names the shared-node stage when the stopped batch has no number', async () => {
    const stopped = { ...summary.stopped_batches[0], batch_no: null };
    renderPage({ summary: { ...summary, stopped_batches: [stopped] } });
    expect(await screen.findByText('Shared-node stage stopped: ZeroDivisionError: chia 0')).toBeInTheDocument();
  });

  it('shows no batch error when no batch stopped', async () => {
    renderPage({ summary: { ...summary, stopped_batches: [] } });
    await screen.findByRole('region', { name: 'Night statistics' });
    expect(screen.queryByText(/stopped:/)).not.toBeInTheDocument();
  });

  it('not_run node shows the error of the batch that stopped it', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /alpha-cho-b/ }));
    await selectNode('n_notrun');
    const panel = screen.getByRole('region', { name: 'Details' });
    expect(await within(panel).findByText('ZeroDivisionError: chia 0')).toBeInTheDocument();
  });
});

describe('Pool DAG: tải lại lỗi', () => {
  it('keeps the canvas and zoom when a graph refetch fails', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderPage();
    await selectNode('n_rank');
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    const zoom = screen.getByTestId('dag-zoom').textContent;
    server.use(http.get(`${POOL_BASE}/nights/:d/graph`, () => HttpResponse.json({ detail: 'hỏng' }, { status: 500 })));

    await act(() => vi.advanceTimersByTimeAsync(30_000));

    expect(await screen.findByText(/Could not refresh the graph/)).toBeInTheDocument();
    expect(screen.getByTestId('dag-zoom').textContent).toBe(zoom);
    expect(node('n_rank')).toBeInTheDocument();
  });
});

describe('Pool DAG: hết phiên', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('treats a login redirect as an expired session', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue({ type: 'opaqueredirect', ok: false, status: 0 } as Response);
    renderWithClient(<PoolDagPage />);
    expect(await screen.findByText('Session expired')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Log in again' })).toHaveAttribute('href', '/oauth2/start');
  });

  it('shows session expired when the session ends while viewing a night', async () => {
    server.use(http.get(`${POOL_BASE}/nights/:d`, () => HttpResponse.json({ detail: 'x' }, { status: 401 })), ...poolDagHandlers());
    renderWithClient(<PoolDagPage />);
    expect(await screen.findByText('Session expired')).toBeInTheDocument();
  });
});

describe('Pool DAG: phân trang alpha dùng node', () => {
  const sharedNode = (offset: number) => ({
    id: 'n_close',
    label: 'close',
    kind: 'field',
    state: 'computed',
    waiting_on: {},
    error: null,
    run_no: 2,
    batch_no: 3,
    stopped_by: null,
    parent_ids: [],
    child_ids: [],
    shared_count: 60,
    alphas_total: 60,
    alphas: Array.from({ length: offset === 0 ? 50 : 10 }, (_, i) => ({
      alpha_id: 1000 + offset + i,
      name: `alpha-${offset + i}`,
      status: 'done',
      node_count: 1,
      note: '',
    })),
  });

  function renderShared() {
    const offsets: string[] = [];
    server.use(
      http.get(`${POOL_BASE}/nights/:d/nodes/:id`, ({ request }) => {
        const offset = new URL(request.url).searchParams.get('offset') ?? '0';
        offsets.push(offset);
        return HttpResponse.json(sharedNode(Number(offset)));
      }),
      ...poolDagHandlers()
    );
    renderWithClient(<PoolDagPage />);
    return offsets;
  }

  it('moves through pages of alphas using a node', async () => {
    renderShared();
    await selectNode('n_close');
    const panel = screen.getByRole('region', { name: 'Details' });
    await within(panel).findByText('alpha-0');
    expect(within(panel).getByText('1–50 of 60')).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: 'Previous alphas' })).toBeDisabled();

    fireEvent.click(within(panel).getByRole('button', { name: 'Next alphas' }));

    expect(await within(panel).findByText('alpha-50')).toBeInTheDocument();
    expect(within(panel).getByText('51–60 of 60')).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: 'Next alphas' })).toBeDisabled();
  });

  it('starts from the first page when another node is selected', async () => {
    const offsets = renderShared();
    await selectNode('n_close');
    const panel = screen.getByRole('region', { name: 'Details' });
    await within(panel).findByText('alpha-0');
    fireEvent.click(within(panel).getByRole('button', { name: 'Next alphas' }));
    await within(panel).findByText('alpha-50');

    await selectNode('n_rank');
    await waitFor(() => expect(offsets.at(-1)).toBe('0'));
  });

  it('hides paging when all alphas fit on one page', async () => {
    renderPage();
    await selectNode('n_rank');
    const panel = screen.getByRole('region', { name: 'Details' });
    await within(panel).findByText('ZeroDivisionError: chia 0');
    expect(within(panel).queryByRole('button', { name: 'Next alphas' })).not.toBeInTheDocument();
  });
});
