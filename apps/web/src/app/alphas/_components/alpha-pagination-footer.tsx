'use client';

type PageItem = number | 'dots';

export function buildPageItems(page: number, pages: number): PageItem[] {
  if (pages <= 1) return [1];

  const keep = new Set<number>([1, pages, page - 1, page, page + 1]);
  const sorted = [...keep].filter((n) => n >= 1 && n <= pages).sort((a, b) => a - b);

  const items: PageItem[] = [];
  let prev = 0;
  for (const n of sorted) {
    if (prev !== 0 && n - prev > 1) items.push('dots');
    items.push(n);
    prev = n;
  }
  return items;
}

export function AlphaPaginationFooter({
  page,
  pages,
  total,
  pageSize,
  onPageChange,
}: {
  page: number;
  pages: number;
  total: number;
  pageSize: number;
  onPageChange: (page: number) => void;
}) {
  const items = buildPageItems(page, pages);

  return (
    <div className="pagination-bottom">
      <div className="pagination-footer">
        <div className="pagination-page-size-control pagination-page-size-control--pagination-footer">
          <span>Page size</span>
          <input
            className="pagination-page-size-control-num"
            min={1}
            max={100}
            type="number"
            value={pageSize}
            name="pageSize"
            readOnly
          />
          <span>out of</span>&nbsp;{total}
        </div>
        <div className="pagination-footer__buttons-container">
          <button
            type="button"
            disabled={page <= 1}
            data-testid="pagination-prev-button"
            className={`pagination-footer__button pagination-footer__button--previous${page <= 1 ? ' pagination-footer__button--disabled' : ' pagination-footer__button--active'}`}
            onClick={() => onPageChange(page - 1)}
          >
            <span>Prev</span>
          </button>

          {items.map((item, idx) => {
            const testId = idx === 0 ? undefined : `pagination-${idx + 1}-button`;
            if (item === 'dots') {
              return (
                <button
                  key="dots"
                  type="button"
                  disabled
                  data-testid={testId}
                  className="pagination-footer__button pagination-footer__button--inactive pagination-footer__button--dots"
                >
                  ...
                </button>
              );
            }
            return (
              <button
                key={item}
                type="button"
                data-testid={testId}
                className={`pagination-footer__button ${item === page ? 'pagination-footer__button--active' : 'pagination-footer__button--inactive'}`}
                onClick={() => onPageChange(item)}
              >
                {item}
              </button>
            );
          })}

          <button
            type="button"
            disabled={page >= pages}
            data-testid="pagination-next-button"
            className={`pagination-footer__button pagination-footer__button--next${page >= pages ? ' pagination-footer__button--disabled' : ' pagination-footer__button--active'}`}
            onClick={() => onPageChange(page + 1)}
          >
            <span>Next</span>
          </button>
        </div>
      </div>
    </div>
  );
}
