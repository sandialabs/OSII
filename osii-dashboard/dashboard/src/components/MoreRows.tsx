import { useListState } from "./ListHistory";
import { useEffect, useRef, type ReactNode } from "react";
import { Button, LinearProgress } from "@mui/material";

/** Put this *inside* the scrolling region. Keep a keyboard/manual fallback.
 * Re-arm only when a new page arrives. A failed page waits for explicit retry. */
export function MoreRows({ cursor, load, busy, failed, children = "Load more" }: {
  cursor: number | string; load: () => void; busy?: boolean; failed?: boolean; children?: ReactNode;
}) {
  const target = useRef<HTMLButtonElement>(null);
  const latest = useRef(load);
  latest.current = load;
  useEffect(() => {
    if (busy || failed || !target.current || !window.IntersectionObserver) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        observer.disconnect();
        latest.current();
      }
    }, { rootMargin: "0px 0px 180px" });
    observer.observe(target.current);
    return () => observer.disconnect();
  }, [cursor, busy, failed]);
  return busy ? <LinearProgress aria-label="Loading more" /> :
    <Button ref={target} size="small" sx={{ alignSelf: "start" }} onClick={load}>
      {failed ? "Retry loading more" : children}
    </Button>;
}

export function ProgressiveList<T>({ items, size = 30, render }: {
  items: T[]; size?: number; render: (item: T, index: number) => ReactNode;
}) {
  const [limit, setLimit] = useListState("limit", size);
  return <>{items.slice(0, limit).map(render)}
    {limit < items.length && <MoreRows cursor={limit} load={() => setLimit(limit + size)} />}
  </>;
}
