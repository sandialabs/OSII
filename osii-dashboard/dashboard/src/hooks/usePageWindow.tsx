import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button } from "@mui/material";
import { useQueries } from "@tanstack/react-query";

type Page<T> = { rows: T[]; next: number | null; previous?: number | null };
type Range = { key: string; offsets: number[]; first: number; last: number; current: number };

/** Scroll a large table without keeping every visited row or polling the
 * whole result set. The owner supplies the initial page and manual jumps.
 * Mark each row with data-page={offset} so changing the window preserves
 * the reader's position even when rows wrap to different heights. */
export function usePageWindow<T>({
  queryKey, start, initial, load, refresh = false, disabled = false, previous,
}: {
  queryKey: unknown[]; start: number; initial: Page<T>;
  load: (offset: number, signal: AbortSignal) => Promise<Page<T>>;
  refresh?: number | false; disabled?: boolean; previous?: (offset: number) => number | null;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const key = JSON.stringify([queryKey, start]);
  const fresh = { key, offsets: [start], first: 0, last: 0, current: start };
  const [state, setState] = useState<Range>(fresh);
  const range = state.key === key ? state : fresh;
  const { offsets, first, last } = range;
  const indices = offsets.slice(first, last + 1);
  const extra = indices.filter(cursor => cursor !== start);
  const queries = useQueries({ queries: extra.map(cursor => ({
    queryKey: [...queryKey, "scroll", cursor],
    queryFn: ({ signal }: { signal: AbortSignal }) => load(cursor, signal),
    gcTime: 0, retry: 1, refetchInterval: refresh, enabled: !disabled,
  })) });
  const pages = indices.flatMap(offset => {
    const page = offset === start ? initial : queries[extra.indexOf(offset)].data;
    return page ? [{ ...page, offset }] : [];
  });
  const anchor = useRef<{ offset: number; top: number }>();
  const previousTop = useRef(0);
  const busy = queries.some(q => q.isPending);
  const error = queries.find(q => q.isError);
  useLayoutEffect(() => {
    if (state.key !== key) {
      setState(fresh);
      if (viewport.current) viewport.current.scrollTop = 0;
      previousTop.current = 0;
      anchor.current = undefined;
    }
  }, [key]);
  useLayoutEffect(() => {
    const el = viewport.current;
    if (!el || disabled || error || !anchor.current) return;
    // Dropping the first page changes scroll height immediately. Prepending
    // only changes it once the previous page arrives.
    if (busy && !pages.some(p => p.offset === indices[0])) return;
    const { offset, top } = anchor.current;
    const row = el.querySelector<HTMLElement>('[data-page="' + offset + '"]');
    if (row) el.scrollTop += row.getBoundingClientRect().top - el.getBoundingClientRect().top - top;
    previousTop.current = el.scrollTop;
    anchor.current = undefined;
  });

  useLayoutEffect(() => {
    const el = viewport.current;
    if (el && el.clientHeight && el.scrollHeight <= el.clientHeight && pages.length < 3) advance(true);
  });

  function advance(fill = false) {
    const el = viewport.current;
    if (!el || disabled || busy || error || !pages.length) return;
    const down = fill || el.scrollTop > previousTop.current;
    const up = el.scrollTop < previousTop.current;
    previousTop.current = el.scrollTop;
    const top = el.getBoundingClientRect().top;
    const marker = top + el.clientHeight / 2;
    const firstRow = (offset: number) => el.querySelector<HTMLElement>('[data-page="' + offset + '"]');
    const current = pages.reduce((cursor, page) =>
      (firstRow(page.offset)?.getBoundingClientRect().top ?? Infinity) <= marker ? page.offset : cursor, pages[0].offset);
    const edge = down ? pages[pages.length - 1] : pages[0];
    const next = down && el.scrollHeight - el.scrollTop - el.clientHeight < 150 ? edge.next
      : up && el.scrollTop < 150 ? offsets[first - 1] ?? edge.previous ?? previous?.(edge.offset) : null;
    const row = firstRow(edge.offset);
    if (next == null || !row || indices.includes(next) || !edge.rows.length) {
      if (current !== range.current) setState({ ...range, current });
      return;
    }
    anchor.current = { offset: edge.offset, top: row.getBoundingClientRect().top - top };
    if (down) {
      setState({ key, offsets: [...offsets.slice(0, last + 1), next], current,
        first: Math.max(first, last - 1), last: last + 1 });
    } else {
      const prepend = first === 0;
      const begin = prepend ? 0 : first - 1;
      setState({ key, offsets: prepend ? [next, ...offsets] : offsets, current,
        first: begin, last: Math.min(last + Number(prepend), begin + 2) });
    }
  }
  const current = pages.find(p => p.offset === range.current) ?? pages[0] ?? { ...initial, offset: start };
  const position = offsets.indexOf(current.offset);
  // A manual jump back to the original page won't change the query key.
  function reset() {
    anchor.current = undefined;
    previousTop.current = 0;
    if (viewport.current) viewport.current.scrollTop = 0;
    setState(fresh);
  }
  return {
    pages, current, position, offsets, reset,
    previous: offsets[position - 1] ?? current.previous ?? previous?.(current.offset) ?? null,
    scroll: { ref: viewport, onScroll: () => advance(), style: { overflowAnchor: "none" as const } },
    warning: error && <Alert severity="warning" action={<Button onClick={() => void error.refetch()}>Retry</Button>}>
      Could not load more rows. {error.error.message}
    </Alert>,
  };
}
