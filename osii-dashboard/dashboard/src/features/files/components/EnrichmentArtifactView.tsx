import { MoreRows } from "../../../components/MoreRows";
import { ScopeBatchResults, type BatchProgress } from "./ScopeBatchResults";
import { buildFileRoute } from "../../../utils/routes";
import { citationMarkdown } from "../../../domain/citations";
import { MathpixText } from "../../../components/text/MathpixText";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  Dialog,
  DialogContent,
  DialogTitle,
  DialogActions,
  Menu,
  MenuItem,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TableSortLabel,
  TextField,
  Typography,
} from "@mui/material";
import ContentCopyOutlinedIcon from "@mui/icons-material/ContentCopyOutlined";
import ViewColumnOutlinedIcon from "@mui/icons-material/ViewColumnOutlined";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { useQuery } from "@tanstack/react-query";
import { getProductHistory, type ProductSelection } from "../../../api/tools";
import type {
  ProvenanceRef,
  ScopeDescribeRequest,
  StandardEnrichmentArtifact,
  StandardEntityListArtifact,
  StandardKnowledgeGraphArtifact,
  StandardTableArtifact,
  StandardWikiMarkdownArtifact,
} from "../../../api/types";

function displayValue(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

function isStandardArtifact(value: unknown): value is StandardEnrichmentArtifact {
  if (!value || typeof value !== "object") return false;
  return Object.prototype.hasOwnProperty.call(artifactRenderers, String((value as { artifact_type?: unknown }).artifact_type));
}

type SortDirection = "asc" | "desc";

function compareValues(left: unknown, right: unknown): number {
  if (typeof left === "number" && typeof right === "number") return left - right;
  return displayValue(left).localeCompare(displayValue(right), undefined, {
    numeric: true,
    sensitivity: "base",
  });
}

function csvCell(value: unknown): string {
  const text = displayValue(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function tableCsv(
  columns: StandardTableArtifact["columns"],
  rows: Array<Record<string, unknown>>,
): string {
  const header = columns.map((column) => csvCell(column.label)).join(",");
  const body = rows.map((row) => (
    columns.map((column) => csvCell(row[column.key])).join(",")
  ));
  return [header, ...body].join("\r\n");
}

function isSourceFileColumn(column: StandardTableArtifact["columns"][number]): boolean {
  return column.key === "source_file" || column.label.trim().toLowerCase() === "source file";
}

function initiallyHiddenColumns(artifact: StandardTableArtifact): string[] {
  // Grouped findings can contain hundreds of names. View rows keeps them accessible.
  const grouped = artifact.columns.some(column => column.key === "group_total");
  const sourceFileColumns = artifact.columns.filter(column =>
    isSourceFileColumn(column) || (grouped && column.key === "members")).map(column => column.key);
  return sourceFileColumns.length < artifact.columns.length ? sourceFileColumns : [];
}

type Evidence = ProductSelection & { scope: ScopeDescribeRequest };

type RowSelection = { numbers: number[]; value: unknown };

function EvidenceRows({ source, numbers, value, close }: RowSelection & { source: Evidence; close: () => void }) {
  const history = useQuery({
    queryKey: ["product-history", source.scope, source.filename],
    queryFn: () => getProductHistory(source.scope, source.filename),
  });
  const data: unknown = history.data?.revisions.find(revision => revision.id === source.revision)?.data;
  const table = isStandardArtifact(data) && data.artifact_type === "table" ? data : undefined;
  return <Dialog open onClose={close} fullWidth maxWidth="md" aria-labelledby="evidence-heading">
    <DialogTitle id="evidence-heading">Source rows · {table?.title ?? source.filename}</DialogTitle>
    <DialogContent>
      {history.isPending ? "Loading source…" : table && numbers.every(n => table.rows[n - 1])
        ? <TableView focus={value} artifact={{
            ...table, rows: numbers.map(n => table.rows[n - 1]),
            row_provenance: numbers.map(n => table.row_provenance?.[n - 1] ?? []),
          }} />
        : <Alert severity="warning">The cited table revision or rows are unavailable.</Alert>}
    </DialogContent>
    <DialogActions><Button onClick={close}>Close</Button></DialogActions>
  </Dialog>;
}

export function TableView({ artifact, source, focus, queryTimeMs }: {
  artifact: StandardTableArtifact; source?: Evidence; focus?: unknown; queryTimeMs?: number;
}) {
  const queryResult = queryTimeMs !== undefined;
  const [selection, select] = useState<RowSelection>();
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(100);
  const sourceLinks = useMemo(() => {
    const links = new Map<Record<string, unknown>, ProvenanceRef>();
    artifact.row_provenance?.forEach((refs, index) => {
      const ref = refs.find(item => item.file_id && item.source_origin?.value === focus)
        ?? (refs.length === 1 ? refs[0] : undefined);
      if (ref?.file_id) links.set(artifact.rows[index], ref);
    });
    return links;
  }, [artifact, focus]);
  // Keep evidence attached to the original row even after sorting.
  const evidence = useMemo(() => {
    const byRow = new Map<Record<string, unknown>, number[]>();
    if (source) artifact.row_provenance?.forEach((refs, index) => {
      const origin = refs.find(ref => ref.source_origin?.revision === source.revision)?.source_origin;
      const numbers = origin?.rows;
      if (Array.isArray(numbers) && numbers.length && numbers.every(n => Number.isInteger(n) && n > 0))
        byRow.set(artifact.rows[index], numbers);
    });
    return byRow;
  }, [artifact, source]);
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortDirection, setSortDirection] = useState<SortDirection>("asc");
  const [copyStatus, setCopyStatus] = useState<string>("");
  const [hiddenColumnKeys, setHiddenColumnKeys] = useState<string[]>(() => (
    queryResult ? [] : initiallyHiddenColumns(artifact)
  ));
  const [columnsAnchor, setColumnsAnchor] = useState<HTMLElement | null>(null);
  const columnSchema = artifact.columns.map((column) => `${column.key}:${column.label}`).join("|");
  const visibleColumns = artifact.columns.filter((column) => !hiddenColumnKeys.includes(column.key));
  useEffect(() => {
    setHiddenColumnKeys(queryResult ? [] : initiallyHiddenColumns(artifact));
  }, [columnSchema, queryResult]);
  const rows = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    const matching = needle ? artifact.rows.filter(row => artifact.columns.some(col =>
      !hiddenColumnKeys.includes(col.key) && displayValue(row[col.key]).toLowerCase().includes(needle))) : artifact.rows;
    if (!sortKey) return matching;
    return [...matching].sort((left, right) => {
      const result = compareValues(left[sortKey], right[sortKey]);
      return sortDirection === "asc" ? result : -result;
    });
  }, [artifact, filter, hiddenColumnKeys, sortDirection, sortKey]);

  const chooseSort = (key: string) => {
    if (sortKey === key) {
      setSortDirection((current) => current === "asc" ? "desc" : "asc");
    } else {
      setSortKey(key);
      setSortDirection("asc");
    }
  };

  const copyCsv = async () => {
    if (!navigator.clipboard) {
      setCopyStatus("Clipboard access is unavailable in this browser.");
      return;
    }
    try {
      await navigator.clipboard.writeText(tableCsv(visibleColumns, rows));
      setCopyStatus("Copied the displayed rows and columns as CSV.");
    } catch {
      setCopyStatus("Unable to copy CSV. Check this browser's clipboard permission.");
    }
  };

  const toggleColumn = (key: string) => {
    const isVisible = !hiddenColumnKeys.includes(key);
    if (isVisible && visibleColumns.length === 1) return;
    setHiddenColumnKeys((current) => (
      isVisible ? [...current, key] : current.filter((item) => item !== key)
    ));
  };

  return (
    <Stack spacing={0.75}>
      <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={1}>
        <Typography variant="caption" color="text.secondary">
          {rows.length} row{rows.length === 1 ? "" : "s"} · {visibleColumns.length} of {artifact.columns.length} columns
          {queryResult && " · " + queryTimeMs + " ms"}
        </Typography>
        <Stack direction="row" flexWrap="wrap" useFlexGap spacing={0.5}>
          {artifact.rows.length > 10 && <TextField size="small" label="Filter rows" value={filter}
            onChange={event => { setFilter(event.target.value); setLimit(100); }} sx={{ maxWidth: 180 }} />}
          <Button
            size="small"
            startIcon={<ViewColumnOutlinedIcon />}
            onClick={(event) => setColumnsAnchor(event.currentTarget)}
          >
            Columns
          </Button>
          <Button size="small" startIcon={<ContentCopyOutlinedIcon />} onClick={() => void copyCsv()}>
            Copy CSV
          </Button>
        </Stack>
      </Stack>
      <Menu
        anchorEl={columnsAnchor}
        open={Boolean(columnsAnchor)}
        onClose={() => setColumnsAnchor(null)}
        MenuListProps={{ "aria-label": "Visible table columns" }}
      >
        {artifact.columns.map((column) => {
          const visible = !hiddenColumnKeys.includes(column.key);
          return (
            <MenuItem
              key={column.key}
              onClick={() => toggleColumn(column.key)}
              disabled={visible && visibleColumns.length === 1}
            >
              <Checkbox checked={visible} size="small" />
              {column.label}{column.unit ? ` (${column.unit})` : ""}
            </MenuItem>
          );
        })}
      </Menu>
      {copyStatus ? <Typography variant="caption" color="text.secondary" aria-live="polite">{copyStatus}</Typography> : null}
      <TableContainer component={Paper} variant="outlined" sx={{ maxHeight: 360 }}>
        <Table stickyHeader size="small" aria-label={artifact.title}>
          <TableHead>
            <TableRow>
              {sourceLinks.size > 0 && <TableCell>Source</TableCell>}
              {visibleColumns.map((column) => (
                <TableCell key={column.key} sortDirection={sortKey === column.key ? sortDirection : false}>
                  <TableSortLabel
                    active={sortKey === column.key}
                    direction={sortKey === column.key ? sortDirection : "asc"}
                    onClick={() => chooseSort(column.key)}
                  >
                    {column.label}
                    {column.unit ? ` (${column.unit})` : ""}
                  </TableSortLabel>
                </TableCell>
              ))}
              {evidence.size > 0 && <TableCell>Evidence</TableCell>}
            </TableRow>
          </TableHead>
          <TableBody>
            {rows.slice(0, limit).map((row, rowIndex) => {
              const ref = sourceLinks.get(row);
              return <TableRow key={rowIndex} hover>
                {sourceLinks.size > 0 && <TableCell>{ref?.file_id &&
                  <Button size="small" href={buildFileRoute({ fileId: ref.file_id, page: ref.page,
                    charStart: ref.char_start, charEnd: ref.char_end, segmentId: ref.segment_id })}
                    target="_blank" rel="noopener">{ref.page ? `p. ${ref.page}` : "Open"}</Button>}</TableCell>}
                {visibleColumns.map((column) => (
                  <TableCell key={column.key} sx={{ maxWidth: 420, overflowWrap: "anywhere" }}>
                    {queryResult && row[column.key] === null ?
                      <Typography component="span" variant="caption" color="text.secondary" fontStyle="italic">NULL</Typography>
                      : Array.isArray(row[column.key]) ? (row[column.key] as unknown[]).map((value, index) =>
                      <span key={index}>{index > 0 && " · "}{value === focus
                        ? <mark>{displayValue(value)}</mark> : displayValue(value)}</span>) : displayValue(row[column.key])}
                  </TableCell>
                ))}
                {evidence.size > 0 && <TableCell>{evidence.has(row) &&
                  <Button size="small" onClick={() => select({ numbers: evidence.get(row) ?? [], value: row.value })}>View rows</Button>}</TableCell>}
              </TableRow>;
            })}
          </TableBody>
        </Table>
      {rows.length > limit && <MoreRows cursor={limit} load={() => setLimit(prev => prev + 100)}>Show more · {limit} of {rows.length}</MoreRows>}
      </TableContainer>
      {source && selection && <EvidenceRows source={source} {...selection} close={() => select(undefined)} />}
    </Stack>
  );
}

function EntityListView({ artifact }: { artifact: StandardEntityListArtifact }) {
  return (
    <Box sx={{ maxHeight: 360, overflowY: "auto", pr: 0.5 }}>
      <Stack spacing={1}>
        {artifact.entities.map((entity) => (
          <Paper key={entity.id} variant="outlined" sx={{ p: 1.5 }}>
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
              <Typography fontWeight={600}>{entity.name}</Typography>
              <Chip size="small" label={entity.entity_type} />
              {(entity.aliases ?? []).map((alias) => (
                <Chip key={alias} size="small" variant="outlined" label={alias} />
              ))}
            </Stack>
            {entity.attributes && Object.keys(entity.attributes).length > 0 ? (
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                {Object.entries(entity.attributes)
                  .map(([key, value]) => `${key}: ${displayValue(value)}`)
                  .join(" · ")}
              </Typography>
            ) : null}
          </Paper>
        ))}
      </Stack>
    </Box>
  );
}

function KnowledgeGraphView({ artifact }: { artifact: StandardKnowledgeGraphArtifact }) {
  const labels = new Map(artifact.nodes.map((node) => [node.id, node.label]));
  const [sortKey, setSortKey] = useState<"source" | "relation" | "target">("source");
  const [sortDirection, setSortDirection] = useState<SortDirection>("asc");
  const edges = useMemo(() => [...artifact.edges].sort((left, right) => {
    const leftValue = sortKey === "source"
      ? labels.get(left.source) ?? left.source
      : sortKey === "target"
        ? labels.get(left.target) ?? left.target
        : left.relation;
    const rightValue = sortKey === "source"
      ? labels.get(right.source) ?? right.source
      : sortKey === "target"
        ? labels.get(right.target) ?? right.target
        : right.relation;
    const result = compareValues(leftValue, rightValue);
    return sortDirection === "asc" ? result : -result;
  }), [artifact.edges, labels, sortDirection, sortKey]);
  const chooseSort = (key: "source" | "relation" | "target") => {
    if (sortKey === key) {
      setSortDirection((current) => current === "asc" ? "desc" : "asc");
    } else {
      setSortKey(key);
      setSortDirection("asc");
    }
  };
  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={1}>
        <Chip label={`${artifact.nodes.length} nodes`} />
        <Chip label={`${artifact.edges.length} relationships`} />
      </Stack>
      <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: 1, maxHeight: 300, overflowY: "auto", pr: 0.5 }}>
        {artifact.nodes.map((node) => (
          <Paper key={node.id} variant="outlined" sx={{ p: 1.25 }}>
            <Typography fontWeight={600}>{node.label}</Typography>
            <Typography variant="caption" color="text.secondary">{node.entity_type}</Typography>
          </Paper>
        ))}
      </Box>
      <TableContainer component={Paper} variant="outlined" sx={{ maxHeight: 360 }}>
        <Table stickyHeader size="small">
          <TableHead>
            <TableRow>
              {(["source", "relation", "target"] as const).map((key) => (
                <TableCell key={key} sortDirection={sortKey === key ? sortDirection : false}>
                  <TableSortLabel active={sortKey === key} direction={sortKey === key ? sortDirection : "asc"} onClick={() => chooseSort(key)}>
                    {key === "relation" ? "Relationship" : `${key[0].toUpperCase()}${key.slice(1)}`}
                  </TableSortLabel>
                </TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {edges.map((edge) => (
              <TableRow key={edge.id}>
                <TableCell>{labels.get(edge.source) ?? edge.source}</TableCell>
                <TableCell>{edge.relation}</TableCell>
                <TableCell>{labels.get(edge.target) ?? edge.target}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </Stack>
  );
}

function WikiView({ artifact }: { artifact: StandardWikiMarkdownArtifact }) {
  return (
    <Box className="markdown-body" sx={{ maxHeight: 640, overflowY: "auto", pr: 1, "& table": { borderCollapse: "collapse" }, "& td, & th": { border: "1px solid", borderColor: "divider", p: 1 } }}>
      <MathpixText text={citationMarkdown(artifact.markdown, artifact.citations)} />
    </Box>
  );
}

// A new visualization registers once here; a new method using an existing
// product format needs no renderer or route changes.
const artifactRenderers: Record<StandardEnrichmentArtifact["artifact_type"], (data: StandardEnrichmentArtifact) => ReactNode> = {
  table: data => <TableView artifact={data as StandardTableArtifact} />,
  entity_list: data => <EntityListView artifact={data as StandardEntityListArtifact} />,
  knowledge_graph: data => <KnowledgeGraphView artifact={data as StandardKnowledgeGraphArtifact} />,
  wiki_markdown: data => <WikiView artifact={data as StandardWikiMarkdownArtifact} />,
};

export function EnrichmentArtifactView({ data, showTitle = true, source }: { data: unknown; showTitle?: boolean; source?: Evidence }) {
  if (data && typeof data === "object" && "artifact_type" in data && data.artifact_type === "scope_batch_run" && "run_id" in data && typeof data.run_id === "string") {
    return <ScopeBatchResults runId={data.run_id} taskId={"task_id" in data && typeof data.task_id === "string" ? data.task_id : undefined} title={"title" in data && typeof data.title === "string" ? data.title : "Whole-scope results"} progress={data as unknown as BatchProgress} />;
  }
  if (!isStandardArtifact(data)) {
    return (
      <Alert severity="info">
        This artifact uses a custom JSON format. Its raw representation is shown below.
        <Box component="pre" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", overflowY: "auto", maxHeight: 360, mt: 1 }}>
          {JSON.stringify(data, null, 2)}
        </Box>
      </Alert>
    );
  }

  return (
    <Stack spacing={1.5}>
      {showTitle && <Typography variant="h6">{data.title}</Typography>}
      {"description" in data && data.description ? (
        <Typography color="text.secondary">{data.description}</Typography>
      ) : null}
      {source && data.artifact_type === "table" ? <TableView key={source.revision} artifact={data} source={source} /> : artifactRenderers[data.artifact_type](data)}
    </Stack>
  );
}
