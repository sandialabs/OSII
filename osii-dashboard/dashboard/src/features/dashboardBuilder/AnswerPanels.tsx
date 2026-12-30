import { useState } from "react";
import {
  Alert, Box, Button, Chip, Divider, LinearProgress, Link as MuiLink, Paper, Stack, Table,
  TableBody, TableCell, TableContainer, TableHead, TableRow, Typography,
} from "@mui/material";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { activeStatus, cancelRun, errorMessage } from "./dashboard";
import { loadAnswer, panelId, type EvidenceRow, type Exchange, type Panel, type Plot, type Point, type View } from "./answers";

const valueLabel = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });
const palette = ["#147d91", "#356aa3", "#8063a5", "#8b641c"];

function EvidenceLink({ source }: { source?: EvidenceRow["source"] }) {
  if (!source || !source.href.startsWith("/files/")) return null;
  return <Stack alignItems="flex-start" spacing={0.4}>
    <MuiLink component={Link} to={source.href} sx={{ overflowWrap: "anywhere" }}>{source.label}</MuiLink>
    <Box component="details" sx={{ fontSize: "0.8rem", color: "text.secondary" }}>
      <Box component="summary" sx={{ cursor: "pointer" }}>Quoted evidence</Box>
      <Box component="blockquote" sx={{ ml: 0, mt: 0.5, mb: 0 }}>{source.quote}</Box>
    </Box>
  </Stack>;
}

function EvidenceTable({ title, columns, rows }: { title: string; columns: string[]; rows: EvidenceRow[] }) {
  const hasSources = rows.some(row => row.source);
  return <TableContainer sx={{ maxHeight: 450, border: 1, borderColor: "divider", borderRadius: 1 }}>
    <Table size="small" stickyHeader aria-label={title}>
      <TableHead><TableRow>
        {columns.map((name, index) => <TableCell key={index} scope="col" sx={{
          fontWeight: 700, minWidth: index === 0 && rows[0]?.sources ? 132 : undefined,
        }}>{name}</TableCell>)}
        {hasSources && <TableCell scope="col" sx={{ fontWeight: 700 }}>Source</TableCell>}
      </TableRow></TableHead>
      <TableBody>{rows.map((row, index) => <TableRow key={index}>
        {row.cells.map((cell, cellIndex) => {
          const evidence = row.sources?.[cellIndex];
          return <TableCell key={cellIndex} sx={{ overflowWrap: "anywhere", verticalAlign: "top",
            whiteSpace: evidence || (row.sources && cellIndex === 0) ? "nowrap" : undefined }}>
            {evidence?.href.startsWith("/files/") ?
              <MuiLink component={Link} to={evidence.href} title={evidence.quote}>{cell}</MuiLink> : cell}
          </TableCell>;
        })}
        {hasSources && <TableCell sx={{ minWidth: 125, verticalAlign: "top" }}><EvidenceLink source={row.source} /></TableCell>}
      </TableRow>)}</TableBody>
    </Table>
  </TableContainer>;
}

function Bars({ plot }: { plot: Plot }) {
  const min = Math.min(0, ...plot.points.map(point => point.value));
  const max = Math.max(0, ...plot.points.map(point => point.value));
  const range = max - min || 1;
  const x = (value: number) => (value - min) / range * 100;
  return <Stack spacing={1.05} component="ul" aria-label={plot.title} sx={{ listStyle: "none", m: 0, p: 0 }}>
    {plot.points.map((point, index) => <Box component="li" key={index} sx={{
      display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr) minmax(0, 1fr) auto", sm: "minmax(0, 28%) minmax(120px, 1fr) 74px" },
      gap: 1.1, alignItems: "center",
    }}>
      <Typography variant="body2" title={point.note || point.label} sx={{ overflowWrap: "anywhere" }}>{point.label}</Typography>
      <Box aria-hidden sx={{ height: 15, borderRadius: 0.5, bgcolor: "action.hover", position: "relative" }}>
        {min < 0 && <Box sx={{ position: "absolute", left: `${x(0)}%`, top: 0, height: "100%", width: "1px", bgcolor: "text.secondary" }} />}
        <Box sx={{ position: "absolute", top: 0, bottom: 0, left: `${x(Math.min(0, point.value))}%`,
          width: `${Math.abs(x(point.value) - x(0))}%`, minWidth: point.value === 0 ? 0 : 2,
          bgcolor: point.value < 0 ? palette[2] : palette[0], borderRadius: 0.5 }} />
      </Box>
      <Typography variant="body2" sx={{ fontVariantNumeric: "tabular-nums", textAlign: "right", fontWeight: 650 }}>{valueLabel.format(point.value)}</Typography>
    </Box>)}
  </Stack>;
}

function timePosition(label: string) {
  if (/^\d{4}$/.test(label)) return Date.parse(`${label}-01-01T00:00:00Z`);
  if (/^\d{4}-\d{2}$/.test(label)) return Date.parse(`${label}-01T00:00:00Z`);
  if (/^\d{4}-\d{2}-\d{2}$/.test(label)) return Date.parse(`${label}T00:00:00Z`);
  return Number(label);
}

function LinePlot({ plot }: { plot: Plot }) {
  const values = plot.points.map(point => point.value);
  const low = Math.min(...values), high = Math.max(...values);
  const margin = (high - low || Math.abs(high) || 1) * 0.12;
  const span = high - low + 2 * margin;
  const magnitude = 10 ** Math.floor(Math.log10(span / 4));
  const units = span / (4 * magnitude);
  const step = magnitude * ([1, 2, 2.5, 5, 10].find(candidate => candidate >= units) ?? 10);
  const min = Math.floor((low - margin) / step) * step;
  const max = Math.ceil((high + margin) / step) * step;
  const times = plot.points.map(point => timePosition(point.label));
  const valid = times.every(Number.isFinite);
  const positions = valid ? times : plot.points.map((_, index) => index);
  const start = Math.min(...positions), end = Math.max(...positions);
  const x = (index: number) => start === end ? 260 : 67 + (positions[index] - start) / (end - start) * 395;
  const y = (value: number) => 190 - (value - min) / (max - min) * 164;
  const ticks = Array.from({ length: Math.round((max - min) / step) + 1 }, (_, index) => min + index * step);
  const line = plot.points.map((point, index) => `${x(index)},${y(point.value)}`).join(" ");
  return <Box>
    <Box component="svg" role="img" aria-label={`${plot.title}. Line plot of ${plot.measure}.`}
      viewBox="0 0 500 222" sx={{ display: "block", width: "100%", color: "text.secondary", maxHeight: 350 }}>
      {ticks.map(tick => <g key={tick}>
        <line x1={62} x2={467} y1={y(tick)} y2={y(tick)} stroke="currentColor" opacity={0.23} />
        <text x={55} y={y(tick) + 4} textAnchor="end" fontSize={14} fill="currentColor">{valueLabel.format(tick)}</text>
      </g>)}
      <polyline points={line} fill="none" stroke={palette[0]} strokeWidth={3} strokeLinejoin="round" />
      {plot.points.map((point, index) => <circle key={index} cx={x(index)} cy={y(point.value)} r={4} fill={palette[0]}>
        <title>{point.label} · {point.note || valueLabel.format(point.value)}</title>
      </circle>)}
      {plot.points.map((point, index) => (index === 0 || index === plot.points.length - 1 || (plot.points.length <= 6 && plot.points.length > 1))
        && <text key={index} x={x(index)} y={213} fill="currentColor" fontSize={14} textAnchor="middle">{point.label.slice(0, 12)}</text>)}
    </Box>
    <Box component="details" sx={{ color: "text.secondary", fontSize: "0.85rem", mt: 1 }}>
      <Box component="summary" sx={{ cursor: "pointer" }}>View plot data</Box>
      <EvidenceTable title={plot.title} columns={["Label", plot.measure]}
        rows={plot.points.map((point: Point) => ({ cells: [point.label, valueLabel.format(point.value)], source: point.source }))} />
    </Box>
  </Box>;
}

function Diagram({ panel }: { panel: Extract<Panel, { kind: "diagram" }> }) {
  const groups = new Map<string, EvidenceRow[]>();
  for (const item of panel.items) {
    const [label] = item.cells;
    groups.set(label, [...(groups.get(label) ?? []), item]);
  }
  return <Box component="ul" aria-label="Evidence map" sx={{
    listStyle: "none", py: 0, pl: 2, pr: 0, m: 0, display: "grid",
    borderLeft: 2, borderColor: "divider",
    gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))" }, gap: 1.5,
  }}>
    {[...groups].map(([label, rows], index) => <Paper component="li" key={label} variant="outlined" sx={{
      p: 1.25, minWidth: 0, position: "relative", borderTop: `3px solid ${palette[index % palette.length]}`,
      "&:nth-of-type(odd)::before": { content: '""', position: "absolute", left: -17, top: 20, width: 16,
        borderTop: 2, borderColor: "divider" },
      "&:nth-of-type(even)::before": { content: { xs: '""', sm: "none" }, position: "absolute", left: -17, top: 20, width: 16,
        borderTop: 2, borderColor: "divider" },
    }}>
      <Typography variant="subtitle2" sx={{ fontWeight: 750, mb: 1, overflowWrap: "anywhere" }}>{label}</Typography>
      <Stack component="ul" spacing={1} sx={{ listStyle: "none", pl: 1, m: 0, borderLeft: 1, borderColor: "divider" }}>
        {rows.map((item, i) => <Box component="li" key={i} sx={{ overflowWrap: "anywhere" }}>
          <Typography variant="body2">{item.cells[1]}</Typography>
          <EvidenceLink source={item.source} />
        </Box>)}
      </Stack>
    </Paper>)}
  </Box>;
}

export function Visualization({ panel }: { panel: Panel }) {
  if (panel.kind === "table") return <EvidenceTable title={panel.title} columns={panel.columns} rows={panel.rows} />;
  if (panel.kind === "diagram") return <Diagram panel={panel} />;
  return <Stack spacing={1.25}>
    <Typography variant="body2" color="text.secondary">{panel.measure}</Typography>
    {panel.kind === "line" ? <LinePlot plot={panel} /> : <Bars plot={panel} />}
    {panel.note && <Typography variant="caption" color="text.secondary">{panel.note}</Typography>}
  </Stack>;
}

const titles: Record<View, string> = { bar: "Bar chart", line: "Line plot", diagram: "Evidence map", table: "Table" };

export function AnswerPanels({ exchange, onComplete, onHide, onKeep, onRedo, onCancel }: {
  exchange: Exchange;
  onComplete: (exchange: Exchange, response: string, panels: string[]) => void;
  onHide: (id: string, panel: string) => void;
  onKeep: (id: string, panel: string) => void;
  onRedo: (exchange: Exchange, view?: View, panel?: string) => void;
  onCancel: (id: string) => void;
}) {
  const query = useQuery({
    queryKey: ["dashboard-answer", exchange.id], queryFn: ({ signal }) => loadAnswer(exchange.id, signal),
    refetchInterval: state => !state.state.data || activeStatus(state.state.data.status) ? 850 : false,
    retry: 1,
  });
  const [cancelError, setCancelError] = useState("");
  const status = query.data?.status, answer = query.data?.result;
  useEffect(() => {
    if (answer && !exchange.response) onComplete(exchange, answer.takeaway || answer.title, answer.panels.map(panelId));
  }, [answer, exchange, onComplete]);

  if (!answer) {
    const running = query.isPending || Boolean(status && activeStatus(status));
    const error = cancelError || query.data?.error || (query.isError ? errorMessage(query.error) : "");
    return <Paper variant="outlined" component="section" sx={{ p: 2 }}>
      <Stack spacing={1.3}>
        <Typography variant="subtitle1" fontWeight={750}>{exchange.question.question}</Typography>
        {running && <><Typography variant="body2" role="status">Reading the sources and building the dashboard…</Typography><LinearProgress /></>}
        {error && <Alert severity="error">{error}</Alert>}
        {status === "cancelled" && <Typography color="text.secondary" variant="body2">Dashboard generation was cancelled.</Typography>}
        <Stack direction="row" justifyContent="flex-end" spacing={1}>
          <Button size="small" onClick={async () => {
            try {
              if (running) await cancelRun(exchange.id);
              onCancel(exchange.id);
            } catch (problem) { setCancelError(errorMessage(problem)); }
          }}>Cancel</Button>
          <Button size="small" disabled={running} onClick={() => onRedo(exchange)}>Redo</Button>
        </Stack>
      </Stack>
    </Paper>;
  }

  const panels = answer.panels.filter(panel => !exchange.hidden.includes(panelId(panel)));
  const plotCount = panels.filter(panel => panel.kind === "line" || panel.kind === "bar").length;
  if (answer.panels.length && !panels.length) return null;
  return <Box component="section" aria-label={answer.title}>
    <Stack spacing={1.25}>
      {!exchange.redoOf && <Box sx={{ px: 0.25 }}>
        <Typography component="h2" variant="h5" fontWeight={750} sx={{ overflowWrap: "anywhere" }}>{answer.title}</Typography>
        {answer.takeaway && <Typography variant="body1" sx={{ mt: 0.7, overflowWrap: "anywhere" }}>{answer.takeaway}</Typography>}
        <Typography variant="caption" color="text.secondary">{answer.coverage}</Typography>
      </Box>}
      {answer.notes.map(note => <Alert key={note} severity="info">{note}</Alert>)}
      <Box sx={{ display: "grid", gap: 1.25, gridTemplateColumns: {
        xs: "minmax(0, 1fr)", lg: plotCount > 1 ? "repeat(2, minmax(0, 1fr))" : "minmax(0, 1fr)",
        xl: plotCount > 2 ? "repeat(3, minmax(0, 1fr))" : undefined,
      } }}>
      {panels.map(panel => {
        const id = panelId(panel);
        const kept = exchange.kept.includes(id);
        return <Paper component="section" variant="outlined" key={id} aria-label={panel.title}
          sx={{ minWidth: 0, overflow: "hidden", display: "flex", flexDirection: "column",
            gridColumn: panel.kind === "table" || panel.kind === "diagram" ? "1 / -1" : undefined }}>
          <Stack direction="row" alignItems="center" justifyContent="space-between" gap={1} sx={{ px: 2, pt: 1.4, pb: 0.5 }}>
            <Box sx={{ minWidth: 0 }}>
              <Typography variant="caption" color="text.secondary">{titles[panel.kind]}</Typography>
              <Typography component="h3" variant="h6" fontWeight={700} sx={{
                overflowWrap: "anywhere", minHeight: plotCount > 1 && (panel.kind === "bar" || panel.kind === "line")
                  ? { lg: "3.2em" } : undefined,
              }}>{panel.title}</Typography>
            </Box>
            {kept && <Chip size="small" label="Kept" color="success" variant="outlined" />}
          </Stack>
          <Box sx={{ p: 2, pt: 1, flex: 1 }}><Visualization panel={panel} /></Box>
          <Divider />
          <Stack direction="row" spacing={0.75} justifyContent="flex-end" sx={{ px: 1.5, py: 0.75 }}>
            <Button size="small" disabled={kept} onClick={() => onHide(exchange.id, id)}>Cancel</Button>
            <Button size="small" onClick={() => onRedo(exchange, panel.kind, panel.id)}>Redo</Button>
            <Button size="small" variant={kept ? "text" : "outlined"} onClick={() => onKeep(exchange.id, id)}>
              {kept ? "Unkeep" : "Keep"}
            </Button>
          </Stack>
        </Paper>;
      })}
      </Box>
      {!answer.panels.length && <Stack direction="row" justifyContent="flex-end" spacing={1}>
        <Button size="small" onClick={() => onCancel(exchange.id)}>Cancel</Button>
        <Button size="small" onClick={() => onRedo(exchange)}>Redo</Button>
      </Stack>}
    </Stack>
  </Box>;
}
