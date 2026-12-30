import { Link } from "react-router-dom";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Alert, Box, Button, Dialog, DialogContent, DialogTitle, IconButton, LinearProgress,
  MenuItem, Paper, Stack, TextField, Typography,
} from "@mui/material";
import { HelpOutline, PlayArrow } from "@mui/icons-material";
import { getDatabaseSchema, queryDatabase, type DatabaseSchema } from "../../../api/database";
import { TableView } from "../../files/components/EnrichmentArtifactView";
import { viewerPath } from "../recordLinks";

/** Keep existing database bookmarks working. */
export function DatabaseExplorerPage() {
  return <Stack spacing={1.5}>
    <Stack direction="row" alignItems="center" gap={1}>
      <Typography component="h1" variant="h5" fontWeight={700}>Database explorer</Typography>
      <Button component={Link} to={viewerPath}>Open Data Viewer</Button>
    </Stack>
    <SqlWorkspace />
  </Stack>;
}

export function SqlWorkspace({ scan, initialTable }: { scan?: string; initialTable?: string }) {
  const schema = useQuery({ queryKey: ["database-schema", scan], queryFn: () => getDatabaseSchema(scan),
    gcTime: 0, retry: false, refetchOnWindowFocus: false });
  if (schema.isPending) return <LinearProgress aria-label="Loading database schema" />;
  if (schema.isError) return <Alert severity="error" action={<Button onClick={() => void schema.refetch()}>Retry</Button>}>{schema.error.message}</Alert>;
  if (!schema.data.available || !schema.data.tables.length) return <Alert severity="info">{schema.data.detail || "No queryable tables."}</Alert>;
  return <Editor schema={schema.data} scan={scan} initialTable={initialTable} />;
}

type Relation = DatabaseSchema["tables"][number];
function preview(table: Relation) {
  const fields = table.columns.slice(0, 6).map(column => '"' + column.name.replace(/"/g, '""') + '"');
  return "SELECT " + fields.join(", ") + '\nFROM "' + table.name.replace(/"/g, '""') + '"\nLIMIT 25';
}

function Editor({ schema, scan, initialTable }: { schema: DatabaseSchema; scan?: string; initialTable?: string }) {
  const first = schema.tables.find(item => item.name === initialTable)
    ?? schema.tables.find(item => item.name === (scan ? "files" : "documents")) ?? schema.tables[0];
  const [selected, setSelected] = useState(first.name);
  const table = schema.tables.find(item => item.name === selected) ?? first;
  const [sql, setSql] = useState(() => preview(first));
  const [limit, setLimit] = useState(100);
  const [help, setHelp] = useState(false);
  const query = useMutation({ gcTime: 0, retry: false,
    mutationFn: (submitted: { sql: string; limit: number }) => queryDatabase(submitted.sql, submitted.limit, scan) });
  const run = () => { if (!query.isPending && sql.trim()) query.mutate({ sql, limit }); };
  const replace = (value: string) => { setSql(value); query.reset(); };
  const suffix = table.columns.some(column => column.name === "suffix");
  const changed = query.variables?.sql !== sql || query.variables.limit !== limit;
  const result = query.data;
  return <Stack spacing={1.25} sx={{ "& .MuiButton-root": { textTransform: "none" },
    "& .MuiButton-text": { color: "secondary.main" } }}>
    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", md: "minmax(0, 1fr) 290px" }, gap: 1.5, pt: 1 }}>
      <Stack spacing={1} sx={{ minWidth: 0 }}>
        <TextField label="SELECT query" multiline minRows={5} maxRows={14} value={sql}
          onChange={event => setSql(event.target.value)}
          onKeyDown={event => {
            if ((event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); run(); }
          }}
          inputProps={{ maxLength: 16000, spellCheck: false }}
          InputProps={{ sx: { fontFamily: "monospace", fontSize: 14, bgcolor: "background.paper" } }} />
        <Stack direction="row" flexWrap="wrap" gap={1} alignItems="center">
          <Button variant="contained" startIcon={<PlayArrow />} disabled={query.isPending || !sql.trim()}
            onClick={run}>{query.isPending ? "Running…" : "Run SELECT"}</Button>
          <TextField select size="small" label="Maximum rows" value={limit} onChange={e => setLimit(Number(e.target.value))} sx={{ width: 140 }}>
            {[25, 100, 200].map(value => <MenuItem key={value} value={value}>{value}</MenuItem>)}
          </TextField>
          <Button disabled={query.isPending} onClick={() => replace("")}>Clear</Button>
          <IconButton size="small" aria-label="About read-only database queries" onClick={() => setHelp(true)}><HelpOutline fontSize="small" /></IconButton>
        </Stack>
      </Stack>
      <Paper component="aside" aria-label="Schema" variant="outlined" sx={{ p: 1.25, minWidth: 0 }}>
        <TextField select fullWidth size="small" label="Library table" value={table.name} onChange={e => setSelected(e.target.value)}>
          {schema.tables.map(item => <MenuItem key={item.name} value={item.name}>{item.name}</MenuItem>)}
        </TextField>
        <Box sx={{ maxHeight: 100, overflow: "auto", my: 0.5, scrollbarGutter: "stable" }}>
          {table.columns.map(column => <Stack direction="row" justifyContent="space-between" gap={1} key={column.name}>
            <Typography component="code" variant="body2" sx={{ fontFamily: "monospace" }}>{column.name}</Typography>
            <Typography variant="caption" color="text.secondary">{column.type}</Typography>
          </Stack>)}
        </Box>
        <Stack direction="row" gap={1} flexWrap="wrap">
          <Button size="small" disabled={query.isPending} onClick={() => replace(preview(table))}>Use table query</Button>
          {schema.tables.some(item => item.name === "document_coverage") && <>
            <Button size="small" disabled={query.isPending}
              onClick={() => replace("SELECT extractor, summary_processor, COUNT(*) AS files, SUM(chunks) AS chunks\nFROM document_coverage\nGROUP BY extractor, summary_processor")}>Coverage</Button>
            <Button size="small" disabled={query.isPending}
              onClick={() => replace("SELECT filename, product, processor, model, input_state, run_id\nFROM product_revisions JOIN documents USING(file_id)\nWHERE is_current = 1 AND run_id IS NULL")}>Missing run IDs</Button>
          </>}
          {suffix && <Button size="small" disabled={query.isPending}
            onClick={() => replace('SELECT suffix, COUNT(*) AS files\nFROM "' + table.name + '"\nGROUP BY suffix\nORDER BY files DESC')}>By file type</Button>}
        </Stack>
      </Paper>
    </Box>
    {query.isPending && <LinearProgress aria-label="Running read-only query" />}
    {query.error && <Alert severity="error">{query.error.message}</Alert>}
    {result && <>
      {result.as_of && <Typography variant="caption">Inspection snapshot · {new Date(result.as_of).toLocaleString()}</Typography>}
      {result.warnings?.map(w => <Alert key={w} severity="warning">{w}</Alert>)}
      {changed && <Typography variant="body2" color="warning.main">Showing the previous query. Run again to update results.</Typography>}
      {(result.limited || result.truncated_cells > 0) && <Alert severity="warning">
        Preview limited. {result.truncated_cells > 0 && result.truncated_cells + " large cells shortened."} Select fewer rows or shorter fields.
      </Alert>}
      <TableView key={query.submittedAt} queryTimeMs={result.elapsed_ms} artifact={{ artifact_type: "table", title: "Query results", columns: result.columns, rows: result.rows }} />
    </>}
    <Dialog open={help} onClose={() => setHelp(false)} maxWidth="sm" fullWidth>
      <DialogTitle>Read-only SQL · {schema.backend === "sqlite" ? "SQLite" : "PostgreSQL"}</DialogTitle>
      <DialogContent><Stack spacing={1.5}>
        <Typography>Pick a table to see its columns. Example buttons replace the editor text. Run with Ctrl or ⌘ + Enter.</Typography>
        <Typography>Query the entire selected source, regardless of record filters. Use one SELECT, including joins, nonrecursive WITH and common aggregates. Only listed fields are available.</Typography>
        <Typography>Each preview allows 2 seconds, 200 rows, 32 columns and about 1 MB. Long values are marked when shortened. Switching sources or leaving this page clears your query and results.</Typography>
        <Button onClick={() => setHelp(false)}>Close</Button>
      </Stack></DialogContent>
    </Dialog>
  </Stack>;
}
