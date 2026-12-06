'use client';

import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';

import { TOOLTIP_WBS_CONTENT } from './tooltip-wbs-content';

const OPEN_EVENT = 'tooltip-wbs:open';

function broadcastOpen(id: string | null) {
  window.dispatchEvent(new CustomEvent<string | null>(OPEN_EVENT, { detail: id }));
}

const POPUP_WIDTH = 275;
const GAP = 6;
const VIEWPORT_MARGIN = 8;

export function computeTooltipWbsPosition(
  dotRect: DOMRect,
  popupSize: { width: number; height: number },
  viewport: { width: number; height: number },
): CSSProperties {
  let left = dotRect.left;
  if (left + popupSize.width + VIEWPORT_MARGIN > viewport.width) {
    left = dotRect.right - popupSize.width;
  }
  left = Math.max(VIEWPORT_MARGIN, Math.min(left, viewport.width - popupSize.width - VIEWPORT_MARGIN));

  let top = dotRect.top - GAP - popupSize.height;
  if (top < VIEWPORT_MARGIN) {
    top = dotRect.bottom + GAP;
  }

  return { position: 'fixed', top, left, width: POPUP_WIDTH, zIndex: 1900 };
}

function isPointInside(x: number, y: number, rect: DOMRect | undefined): boolean {
  if (!rect) return false;
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}

export function TooltipWbs({ id, btnClassName }: { id: string; btnClassName?: string }) {
  const content = TOOLTIP_WBS_CONTENT[id];
  const dotClassName = btnClassName ? `tooltip-wbs__btn ${btnClassName}` : 'tooltip-wbs__btn';
  const dotRef = useRef<HTMLDivElement>(null);
  const popupRef = useRef<HTMLDivElement>(null);
  const [isOpen, setIsOpen] = useState(false);
  const [style, setStyle] = useState<CSSProperties>({ position: 'fixed', top: -9999, left: -9999 });

  useEffect(() => {
    function onOpen(e: Event) {
      setIsOpen((e as CustomEvent<string | null>).detail === id);
    }
    window.addEventListener(OPEN_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_EVENT, onOpen);
  }, [id]);

  useEffect(() => {
    if (!isOpen || !dotRef.current) return;
    const dotRect = dotRef.current.getBoundingClientRect();
    const height = popupRef.current?.getBoundingClientRect().height ?? 0;
    setStyle(
      computeTooltipWbsPosition(
        dotRect,
        { width: POPUP_WIDTH, height },
        { width: window.innerWidth, height: window.innerHeight },
      ),
    );
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;

    function handleAway(x: number, y: number) {
      const insideDot = isPointInside(x, y, dotRef.current?.getBoundingClientRect());
      const insidePopup = isPointInside(x, y, popupRef.current?.getBoundingClientRect());
      if (!insideDot && !insidePopup) broadcastOpen(null);
    }
    function onMouseMove(e: MouseEvent) {
      handleAway(e.clientX, e.clientY);
    }
    function onMouseDown(e: MouseEvent) {
      handleAway(e.clientX, e.clientY);
    }
    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mousedown', onMouseDown);
    return () => {
      document.removeEventListener('mousemove', onMouseMove);
      document.removeEventListener('mousedown', onMouseDown);
    };
  }, [isOpen]);

  if (!content) {
    return <div className={dotClassName} />;
  }

  return (
    <>
      <div ref={dotRef} className={dotClassName} onClick={() => broadcastOpen(isOpen ? null : id)} />
      {isOpen &&
        typeof document !== 'undefined' &&
        createPortal(
          <div data-suir-portal="true">
            <div style={style}>
              <div ref={popupRef} className="ui top right basic popup transition visible tooltip-wbs">
                <div className="tooltip-wbs__content">
                  <div
                    className={
                      content.link
                        ? 'tooltip-wbs__content-header'
                        : 'tooltip-wbs__content-header tooltip-wbs__content-header--full'
                    }
                  >
                    <span>{content.header}</span>:
                  </div>
                  {content.link && (
                    <div className="tooltip-wbs__content-link">
                      <a href={content.link.href} target="blank">
                        <i aria-hidden="true" className="external icon" />
                        <span>{content.link.label ?? 'Learn more >'}</span>
                      </a>
                    </div>
                  )}
                  <div className="tooltip-wbs__content-description">
                    <span>{content.description}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
