import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Box, Button, IconButton, Stack, TextField, Tooltip, Typography } from "@mui/material";
import { ChevronLeftOutlined, ChevronRightOutlined, OpenInNewOutlined } from "@mui/icons-material";

export const readerHeight = (compact: boolean) => compact ? "68vh" : "max(340px, calc(100dvh - 200px))";

export function OriginalLink({ url }: { url: string }) {
  return <Tooltip title="Open original in a new tab">
    <IconButton size="small" component="a" href={url} target="_blank" rel="noreferrer">
      <OpenInNewOutlined fontSize="small" />
    </IconButton>
  </Tooltip>;
}

/** Only mount sheets near the viewport. Measure the real height of each
 * sheet, including mixed paper sizes and changes to split-pane width. */
export function ScrollDocument({ count, page, compact, name, onPageChange, render, actions }: {
  count: number; page: number; compact: boolean; name: "Page" | "Slide";
  onPageChange?: (page: number) => void; render: (page: number) => ReactNode;
  actions: (page: number) => ReactNode;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const [input, setInput] = useState<string | null>(null);
  const clamp = (n: number) => Math.min(Math.max(n, 1), count);
  const sheets = useVirtualizer({
    count, getScrollElement: () => viewport.current,
    estimateSize: () => name === "Slide" ? 520 : compact ? 860 : 1180, overscan: 1,
    gap: 12, paddingStart: 12, paddingEnd: 12,
  });
  const items = sheets.getVirtualItems();
  const top = sheets.scrollOffset ?? 0;
  const marker = top + (sheets.scrollRect?.height ?? 0) * .4;
  const atEnd = top > 0 && top + (sheets.scrollRect?.height ?? 0) >= sheets.getTotalSize() - 2;
  const current = atEnd ? count : (items.find(item => item.end > marker)?.index ?? clamp(page) - 1) + 1;
  const jump = (n: number) => {
    sheets.scrollToIndex(clamp(n) - 1, { align: "start" });
    onPageChange?.(clamp(n));
  };
  const reported = useRef<number>();
  const scrolled = useRef(false);
  useLayoutEffect(() => {
    // An echoed page number must never snap a partially read page back to its top.
    if (reported.current === page) { reported.current = undefined; return; }
    scrolled.current = false;
    if (page > 1 || sheets.scrollOffset) sheets.scrollToIndex(clamp(page) - 1, { align: "start" });
  }, [page, count, sheets]);

  useEffect(() => {
    if (!scrolled.current || !onPageChange || current === page || sheets.isScrolling) return;
    const timer = setTimeout(() => {
      reported.current = current;
      onPageChange(current);
    }, 250);
    return () => clearTimeout(timer);
  }, [current, page, onPageChange, sheets.isScrolling]);

  function commit() {
    setInput(null);
    if (input?.trim() && Number.isInteger(Number(input))) jump(Number(input));
  }
  return <Stack spacing={0.5} sx={{ minWidth: 0 }}>
    <Stack direction="row" gap={0.5} alignItems="center" flexWrap="wrap">
      {compact && name === "Page" && <Typography variant="subtitle2" fontWeight={600}>Source PDF</Typography>}
      <IconButton size="small" aria-label="Prev" disabled={current <= 1} onClick={() => jump(current - 1)}><ChevronLeftOutlined /></IconButton>
      {input === null ? <Tooltip title={"Go to " + name.toLowerCase()} describeChild>
        <Button size="small" color="inherit" onClick={() => setInput(String(current))}
          sx={{ textTransform: "none", fontVariantNumeric: "tabular-nums" }}>{name} {current} of {count}</Button>
      </Tooltip> : <TextField autoFocus size="small" value={input} onFocus={event => event.target.select()}
        inputProps={{ "aria-label": "Go to " + name.toLowerCase(), inputMode: "numeric" }}
        onChange={event => setInput(event.target.value)} onBlur={commit}
        onKeyDown={event => {
          if (event.key === "Enter") commit();
          if (event.key === "Escape") setInput(null);
        }} sx={{ width: 94, "& input": { py: 0.7 } }} />}
      <IconButton size="small" aria-label="Next" disabled={current >= count} onClick={() => jump(current + 1)}><ChevronRightOutlined /></IconButton>
      {actions(current)}
    </Stack>
    <Box ref={viewport} onWheel={() => { scrolled.current = true; }}
      onTouchMove={() => { scrolled.current = true; }} onKeyDown={() => { scrolled.current = true; }}
      onPointerDown={() => { scrolled.current = true; }} role="region" aria-label={name === "Page" ? "PDF pages" : "Presentation slides"} tabIndex={0}
      sx={{ height: readerHeight(compact), border: 1, borderColor: "divider", borderRadius: 1.25,
        overflow: "auto", overflowAnchor: "none", bgcolor: "#e2e8f0" }}>
      <div style={{ height: sheets.getTotalSize(), position: "relative" }}>
        {items.map(item => <div key={item.key} data-index={item.index} ref={sheets.measureElement}
          role="group" aria-label={name + " " + (item.index + 1)}
          style={{ position: "absolute", width: "100%", top: 0, transform: "translateY(" + item.start + "px)" }}>
          {render(item.index + 1)}
        </div>)}
      </div>
    </Box>
  </Stack>;
}
