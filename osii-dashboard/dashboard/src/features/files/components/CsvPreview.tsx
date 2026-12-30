import { useEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Alert, Box, Button, LinearProgress, Stack, TableSortLabel, TextField, Typography } from "@mui/material";
import { parse } from "csv-parse/browser/esm";
import { OriginalLink, readerHeight } from "./ScrollDocument";

// A parser lives for the whole stream. Quoted newlines, escaped quotes and
// multibyte characters can span any number of byte ranges.
async function* readRows(url: string, tsv: boolean, signal: AbortSignal) {
  let offset = 0, total = Infinity, etag: string | null = null;
  const decoder = new TextDecoder();
  const batch: string[][] = [];
  let parser: ReturnType<typeof parse> | undefined;
  while (offset < total) {
    const end = offset + 32 * 1024 - 1;
    const response = await fetch(url, { headers: { Range: "bytes=" + offset + "-" + end }, signal });
    if (response.status === 416 && !offset && response.headers.get("Content-Range")?.endsWith("/0")) return;
    if (!response.ok) throw Error("Cannot read this file (HTTP " + response.status + ").");
    const range = response.headers.get("Content-Range")?.match(/^bytes (\d+)-\d+\/(\d+)$/);
    if ((offset && (!range || etag !== response.headers.get("ETag"))) || (range && Number(range[1]) !== offset))
      throw Error("The file changed. Reopen the preview.");
    etag = response.headers.get("ETag");
    const bytes = new Uint8Array(await response.arrayBuffer());
    total = range ? Number(range[2]) : bytes.length;
    if (!bytes.length) break;
    if (!parser) {
      const line = new TextDecoder().decode(bytes).split(/[\r\n]/, 1)[0].replace(/"[^"]*"/g, "");
      const delimiter = tsv ? "\t" : [",", ";", "\t"].sort((a, b) => line.split(b).length - line.split(a).length)[0];
      parser = parse({ delimiter, bom: true, relax_column_count: true, skip_empty_lines: true, max_record_size: 2 ** 20 });
      parser.on("data", (row: string[]) => batch.push(row));
    }
    offset += bytes.length;
    const stream = parser;
    const chunk = decoder.decode(bytes, { stream: offset < total });
    await new Promise<void>((resolve, reject) => {
      const done = () => { stream.removeListener("error", reject); resolve(); };
      stream.once("error", reject);
      if (offset >= total) {
        stream.once("end", done);
        stream.end(chunk);
      } else stream.write(chunk, (error?: Error | null) => { if (!error) done(); });
    });
    while (batch.length >= 200 || (batch.length && offset >= total)) {
      const rows = batch.splice(0, 200);
      yield { rows, complete: offset >= total && !batch.length };
    }
  }
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

export default function CsvPreview({ url, compact, tsv }: { url: string; compact: boolean; tsv: boolean }) {
  const viewport = useRef<HTMLDivElement>(null);
  const [rows, setRows] = useState<string[][]>([]);
  const [term, setTerm] = useState("");
  const [searchAll, setSearchAll] = useState(false);
  const [sort, setSort] = useState<{ column: number; desc: boolean }>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [complete, setComplete] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const more = useRef<() => void>();
  useEffect(() => {
    const controller = new AbortController();
    const pages = readRows(url, tsv, controller.signal);
    let busy = false;
    setRows([]); setError(""); setComplete(false);
    more.current = async () => {
      if (busy) return;
      busy = true;
      setLoading(true);
      try {
        const { value, done } = await pages.next();
        if (controller.signal.aborted) return;
        if (value) setRows(previous => previous.concat(value.rows));
        setComplete(done || !!value?.complete);
      } catch (e) {
        if (!controller.signal.aborted) setError((e as Error).message);
      } finally {
        busy = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    more.current();
    return () => { controller.abort(); void pages.return(); };
  }, [url, tsv, attempt]);

  const columns = useMemo(() => Array.from({ length: rows.reduce((n, row) => Math.max(n, row.length), 0) },
    (_, i) => rows[0]?.[i] || "Column " + (i + 1)), [rows]);
  const visible = useMemo(() => {
    const search = term.trim().toLowerCase();
    const indices = rows.flatMap((row, index) =>
      index && (!search || row.some(cell => cell.toLowerCase().includes(search))) ? [index] : []);
    if (sort) indices.sort((a, b) => (sort.desc ? -1 : 1) *
      collator.compare(rows[a][sort.column] ?? "", rows[b][sort.column] ?? ""));
    return indices;
  }, [rows, term, sort]);
  const list = useVirtualizer({ count: visible.length, getScrollElement: () => viewport.current,
    estimateSize: () => 35, overscan: 6, scrollMargin: 36 });
  const items = list.getVirtualItems();
  const last = items[items.length - 1]?.index ?? -1;
  useEffect(() => {
    if (!loading && !complete && !error && (searchAll || ((!term || visible.length >= 40) && last >= visible.length - 12)))
      more.current?.();
  }, [last, loading, complete, error, term, rows.length, visible.length, searchAll]);
  useEffect(() => { if (viewport.current) viewport.current.scrollTop = 0; }, [term, sort]);

  const grid = { display: "grid", gridTemplateColumns: "64px repeat(" + columns.length + ", minmax(165px, 1fr))",
    width: "100%", minWidth: 64 + 165 * columns.length };
  return <Stack gap={0.75}>
    <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
      <TextField label={complete ? "Filter rows" : "Filter loaded rows"} type="search" size="small"
        value={term} onChange={event => { setTerm(event.target.value); setSearchAll(false); }} sx={{ width: 200 }} />
      <Typography variant="caption" color="text.secondary">
        {term && visible.length.toLocaleString() + " of "}{Math.max(0, rows.length - 1).toLocaleString()} rows{!complete && " loaded"}
      </Typography>
      {term && !complete && !error && <Button size="small" onClick={() => setSearchAll(!searchAll)}>
        {searchAll ? "Stop search" : "Search remaining rows"}
      </Button>}
      <Box flex={1} /><OriginalLink url={url} />
    </Stack>
    {loading && <LinearProgress />}
    {error && <Alert severity="error" action={<Button onClick={() => setAttempt(n => n + 1)}>Retry</Button>}>{error}</Alert>}
    <Box ref={viewport} role="table" aria-label="Spreadsheet" tabIndex={0} sx={{
      height: readerHeight(compact), overflow: "auto", border: 1, borderColor: "divider", borderRadius: 1,
      "& [role=cell], & [role=columnheader], & [role=rowheader]": { px: 1, py: .7, borderRight: 1, borderBottom: 1,
        borderColor: "divider", overflowWrap: "anywhere", whiteSpace: "pre-wrap", fontSize: 13 },
      "& [role=rowheader], & [role=columnheader]:first-of-type": { position: "sticky", left: 0,
        bgcolor: "#e8edf4", textAlign: "right", fontVariantNumeric: "tabular-nums", zIndex: 1 },
    }}>
      {!!columns.length && <Box role="row" sx={{ ...grid, position: "sticky", top: 0, zIndex: 2, bgcolor: "#e8edf4", fontWeight: 700 }}>
        <Box role="columnheader">#</Box>
        {columns.map((name, i) => <Box role="columnheader" key={i}>
          <TableSortLabel active={sort?.column === i} direction={sort?.column === i && sort.desc ? "desc" : "asc"}
            onClick={() => setSort(sort?.column === i && sort.desc ? undefined : { column: i, desc: sort?.column === i })}>
            {name}
          </TableSortLabel>
        </Box>)}
      </Box>}
      {!loading && !visible.length && !error && <Typography sx={{ p: 2 }}>
        {term ? complete ? "No matching rows." : "No matches in loaded rows." : "No data rows."}
      </Typography>}
      <div style={{ height: list.getTotalSize() }}>
        <div style={{ transform: "translateY(" + ((items[0]?.start ?? 36) - 36) + "px)" }}>
          {items.map(item => {
            const index = visible[item.index];
            return <Box key={index} role="row" ref={list.measureElement} data-index={item.index}
              sx={{ ...grid, bgcolor: item.index % 2 ? "grey.50" : "background.paper", "&:hover": { bgcolor: "action.hover" } }}>
              <Box role="rowheader">{index}</Box>
              {columns.map((_, i) => <Box role="cell" key={i}>{rows[index][i]}</Box>)}
            </Box>;
          })}
        </div>
      </div>
    </Box>
  </Stack>;
}
