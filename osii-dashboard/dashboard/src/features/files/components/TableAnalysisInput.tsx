import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, IconButton, LinearProgress, MenuItem, Stack, TextField, Tooltip } from "@mui/material";
import HelpOutline from "@mui/icons-material/HelpOutline";
import { listProducts, type ProductSelection, type ToolMethod } from "../../../api/tools";
import type { ScopeDescribeRequest } from "../../../api/types";

export function useTableAnalysisInput(scope: ScopeDescribeRequest, method: ToolMethod | undefined,
  config: Record<string, unknown>, setConfig: (next: Record<string, unknown>) => void) {
  const enabled = method?.inputs?.includes("table");
  const query = useQuery({
    queryKey: ["products", "list", scope],
    queryFn: () => listProducts(scope),
    enabled: Boolean(enabled),
  });
  const [selection, select] = useState<ProductSelection>();
  if (!enabled || !method) return { ready: true, controls: null, reset: () => select(undefined) };

  const tables = (query.data?.products ?? []).filter(item =>
    item.artifact_type === "table" && item.revision && item.columns?.length);
  const current = tables.find(item => item.filename === selection?.filename && item.revision === selection?.revision);
  const columns = current?.columns ?? [];
  const fields = Object.entries(method.config_schema.properties ?? {}).filter(([, prop]) => prop.format === "table-column");
  const required = method.config_schema.required ?? [];
  const ready = Boolean(current && !query.isError && fields.every(([key]) =>
    !required.includes(key) || columns.some(column => column.key === config[key])));
  const controls = query.isPending ? <LinearProgress aria-label="Loading saved tables" />
    : query.isError ? <Alert severity="error">Could not load saved tables.</Alert>
    : !tables.length ? <Alert severity="info">No saved tables here. Choose another scope or run a tool that produces a table first.</Alert>
    : <Stack spacing={1}>
      {selection && !current && <Alert severity="warning">The table changed. Select the current version to continue.</Alert>}
      <Stack direction={{ xs: "column", sm: "row" }} gap={1} useFlexGap flexWrap="wrap" alignItems="center">
        <TextField select size="small" label="Saved table" value={current?.filename ?? ""}
          sx={{ flex: 2, minWidth: 200, maxWidth: "100%" }} onChange={event => {
            const table = tables.find(item => item.filename === event.target.value);
            if (table?.revision) select({ filename: table.filename, revision: table.revision });
            const next = { ...config };
            for (const [key] of fields) delete next[key];
            setConfig(next);
          }}>
          {tables.map(table => <MenuItem value={table.filename} key={table.filename}>
            {table.title} · {table.row_count?.toLocaleString()} rows
            {tables.some(other => other !== table && other.title === table.title) ? " · " + table.filename : ""}
          </MenuItem>)}
        </TextField>
        {fields.map(([key, property]) => <TextField select key={key} label={property.title ?? key}
          size="small" disabled={!current} required={required.includes(key)} value={current ? config[key] ?? "" : ""}
          sx={{ flex: 1, minWidth: 160, maxWidth: "100%" }} onChange={event => {
            const next = { ...config };
            if (event.target.value) next[key] = event.target.value;
            else delete next[key];
            setConfig(next);
          }}>
          {!required.includes(key) && <MenuItem value="">None</MenuItem>}
          {columns.map(column => <MenuItem key={column.key} value={column.key}>{column.label}</MenuItem>)}
        </TextField>)}
        <Tooltip title="Analysis uses the selected revision. A finding links back to that table. Count each value once per row. Count distinct agencies per lesson, or group by agency to see separate rows.">
          <IconButton size="small" aria-label="About table analysis"><HelpOutline fontSize="small" /></IconButton>
        </Tooltip>
      </Stack>
    </Stack>;
  return { ready, controls, selection: current ? selection : undefined, reset: () => select(undefined) };
}
