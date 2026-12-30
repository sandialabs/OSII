import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Alert, Box, Button, Chip, IconButton, LinearProgress, MenuItem, Paper, Stack, TextField,
  Tooltip, Typography } from "@mui/material";
import SettingsOutlined from "@mui/icons-material/SettingsOutlined";
import HelpOutline from "@mui/icons-material/HelpOutline";
import TextSnippetOutlined from "@mui/icons-material/TextSnippetOutlined";
import SummarizeOutlined from "@mui/icons-material/SummarizeOutlined";
import ExtensionOutlined from "@mui/icons-material/ExtensionOutlined";
import HubOutlined from "@mui/icons-material/HubOutlined";
import DnsOutlined from "@mui/icons-material/DnsOutlined";
import CableOutlined from "@mui/icons-material/CableOutlined";
import WarningAmberRounded from "@mui/icons-material/WarningAmberRounded";
import CheckCircleOutline from "@mui/icons-material/CheckCircleOutline";
import ErrorOutline from "@mui/icons-material/ErrorOutline";
import { apiJson } from "../../../api/client";
import { listProcessorEndpoints } from "../../../api/queue";
import { getToolCatalog } from "../../../api/tools";
import type { SetupSummary } from "../../../api/types";
import { processorGroups, type ProcessorKind } from "../../../domain/processorActions";
import { flowTestError } from "../../../domain/processingFlowTests";
import { QUEUE_ACTIVITY_PATH } from "../../../utils/routes";
import { RegisterProcessor, ServiceControls } from "../components/ServiceControls";
import { modelChecks, otherChecks, processorChecks, scopeNames, type Check } from "../serviceChecks";
import { ProcessorModels } from "../components/ProcessorModels";
import { useServiceTests } from "../serviceTests";

const processorIcons: Record<ProcessorKind, typeof DnsOutlined> = {
  extractor: TextSnippetOutlined,
  synthesizer: SummarizeOutlined,
  enricher: ExtensionOutlined,
  embedder: HubOutlined,
};

function ServiceSection({ title, checks, empty, action }: { title: string; action?: ReactNode; checks: Check[]; empty?: string }) {
  const groups = new Map<string, Check[]>();
  for (const check of checks) {
    const key = check.connection?.id ?? check.kind ?? check.role;
    const group = groups.get(key);
    if (group) group.push(check);
    else groups.set(key, [check]);
  }

  if (!checks.length && !empty) return null;
  const count = checks[0]?.connection ? groups.size : checks.length;
  return <Stack spacing={0.875}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <Typography component="h2" variant="subtitle1" fontWeight={750}>{title}</Typography>
      <Box component="span" sx={{ px: .75, bgcolor: "#e6ecf1", borderRadius: 1, color: "#435869", fontSize: 12, fontWeight: 600 }}>{count}</Box>
      <Box sx={{ flex: 1, borderTop: 1, borderColor: "divider" }} />
      {action}
    </Stack>
    {!checks.length && <Typography variant="body2" color="text.secondary">{empty}</Typography>}
    {Array.from(groups, ([key, rows]) => {
      const { connection, kind, role } = rows[0];
      const heading = kind ? processorGroups[kind] : connection?.name ?? role;
      const Icon = kind ? processorIcons[kind] : connection ? CableOutlined : DnsOutlined;
      return (
        <Paper role="group" aria-label={heading} key={key} variant="outlined" sx={{
          display: "grid", gridTemplateColumns: "148px minmax(0, 1fr)", overflow: "hidden",
          borderColor: "#cedce2", "@container (max-width: 749px)": { gridTemplateColumns: "minmax(0, 1fr)" },
        }}>
          <Box sx={{
            display: "flex", alignItems: "flex-start", gap: 1, px: 1.5, py: 1.5,
            bgcolor: connection ? "#eef1fb" : "#e7f3f6", color: connection ? "#384782" : "secondary.main",
            borderRight: "1px solid #d1e4e9",
            "@container (max-width: 749px)": { py: .625, borderRight: 0, borderBottom: "1px solid #d1e4e9" },
          }}>
            <Icon sx={{ fontSize: 19, mt: "1px" }} />
            <Typography component="h3" variant="body2" fontWeight={700} sx={{ overflowWrap: "anywhere" }}>
              {heading}
            </Typography>
          </Box>
          <Box sx={{ minWidth: 0, containerType: "inline-size" }}>
            {rows.map(check => {
              const key = JSON.stringify([check.id, check.url, check.sample,
                check.processorId && check.models?.assignments[check.processorId]]);
              return <ServiceRow key={key} testKey={key} check={check} />;
            })}
          </Box>
        </Paper>
      );
    })}
  </Stack>;
}

function ServiceRow({ check, testKey }: { check: Check; testKey: string }) {
  const { tests, run } = useServiceTests();
  const { running, result } = tests[testKey] ?? {};
  const [copy, setCopy] = useState("Copy details");
  const status = running ? "Testing…" : !result ? check.state.charAt(0).toUpperCase() + check.state.slice(1)
    : result.ok === null ? "Untested" : result.ok ? "Passed" : "Failed";
  const problem = running ? undefined : result ? (result.ok ? undefined : flowTestError(result, "Copy details")) : check.warning;
  const failed = status === "Failed";
  const warning = !running && !failed && (problem || status === "Check setup" || status === "Stopped");
  const connected = ["Connected", "Running", "External"].includes(status);
  const detail = check.connection
    ? check.connection.model && check.role
    : check.formats?.join(", ") || check.scopes?.map(scope => scopeNames[scope] || scope).join(" · ");

  return <Box component="section" aria-label={check.name} sx={{
    px: 1.25, py: .625, "& + &": { borderTop: 1, borderColor: "divider" },
    bgcolor: failed ? "#fff4f3" : warning ? "#fffbf2" : undefined,
    "&:hover": { boxShadow: "inset 3px 0 #66cee3" },
  }}>
    <Box sx={{
      display: "grid", alignItems: "center", columnGap: 1.5,
      gridTemplateColumns: "minmax(0, 1.25fr) minmax(0, 1fr) 104px 84px 30px",
      gridTemplateAreas: '"name detail status test settings"',
      "@container (max-width: 689px)": {
        gridTemplateColumns: "minmax(0, 1fr) 104px 84px 30px",
        gridTemplateAreas: '"name status test settings" "detail status test settings"',
      },
      "@container (max-width: 519px)": {
        gridTemplateColumns: "minmax(0, 1fr) 84px 30px", columnGap: .75,
        gridTemplateAreas: '"name status status" "detail test settings"',
      },
    }}>
      <Box sx={{ gridArea: "name", minWidth: 0 }}>
        <Typography variant="body2" fontWeight={650} sx={{ overflowWrap: "anywhere", lineHeight: 1.35 }}>
          {check.connection ? check.connection.model || check.role : check.name}
        </Typography>
        <Typography component="div" variant="caption" color="text.secondary" noWrap title={check.url} lineHeight={1.4}>{check.url}</Typography>
      </Box>
      {(check.kind || detail) && <Box sx={{ gridArea: "detail", minWidth: 0 }}>
        {check.kind && <Typography variant="body2">{check.role}</Typography>}
        {detail && <Typography component="div" variant="caption" color="text.secondary" noWrap title={detail} lineHeight={1.4}>
          {detail}
        </Typography>}
      </Box>}
      <Stack direction="row" alignItems="center" gap={.625} role="status" sx={{
        gridArea: "status", color: failed ? "error.dark" : warning ? "#8a4b08" : result?.ok ? "success.dark" : "text.secondary",
        fontSize: "0.8rem", fontWeight: 600, whiteSpace: "nowrap",
      }}>
        {failed ? <ErrorOutline sx={{ fontSize: 17 }} /> : warning ? <WarningAmberRounded sx={{ fontSize: 17 }} />
          : result?.ok ? <CheckCircleOutline sx={{ fontSize: 17 }} />
          : <Box sx={{ width: 7, height: 7, mx: "4px", borderRadius: "50%", bgcolor: connected ? "success.main" : "text.disabled" }} />}
        {status}
      </Stack>
      {check.test && <Button size="small" variant="outlined" color="secondary" disabled={running} onClick={() => { setCopy("Copy details"); void run(testKey, check); }}
        sx={{ gridArea: "test", textTransform: "none", whiteSpace: "nowrap", fontWeight: 600, px: .75 }}>
        Test{check.sample ? " " + check.sample : ""}
      </Button>}
      <Tooltip title="Configure">
        <IconButton component={Link} size="small" sx={{ gridArea: "settings" }} to={check.configure} aria-label={`Configure ${check.name}`}>
          <SettingsOutlined fontSize="small" />
        </IconButton>
      </Tooltip>
    </Box>
    {check.processorId && <ProcessorModels id={check.processorId} name={check.name} models={check.models} disabled={running} />}
    {problem && <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap" mt={.25}>
      <Typography variant="caption" color={failed ? "error.dark" : "#8a4b08"} sx={{ flex: "1 1 220px", overflowWrap: "anywhere" }}>
        {problem}
      </Typography>
      {result && <Button size="small" color="secondary" sx={{ ml: "auto", textTransform: "none" }} onClick={async () => {
        try { await navigator.clipboard.writeText(JSON.stringify({ service: check.name, url: check.url, result }, null, 2)); setCopy("Copied"); }
        catch { setCopy("Copy unavailable"); }
      }}>{copy}</Button>}
    </Stack>}
  </Box>;
}

export default function ServicesPage({ intake = false }: { intake?: boolean }) {
  const [params, setParams] = useSearchParams();
  const scope = params.get("scope") || "all";
  const advanced = params.get("mode") === "advanced";
  const navigate = useNavigate();
  const changeScope = (value: string) => {
    if (intake) navigate("/intake/advanced" + (value === "all" ? "" : "?scope=" + encodeURIComponent(value)) + "#services");
    else setParams({ scope: value, ...(advanced ? { mode: "advanced" } : {}) });
  };
  const extension = scope === "object" && /^\.[\w-]{1,24}$/.test(params.get("ext") ?? "") ? params.get("ext")! : "";
  const [help, setHelp] = useState(false);
  const setup = useQuery({ queryKey: ["service-summary"], queryFn: () =>
    apiJson<SetupSummary>("/api/admin/setup?include_source=false"), refetchOnWindowFocus: false });
  const endpoints = useQuery({ queryKey: ["service-endpoints"], queryFn: listProcessorEndpoints, refetchOnWindowFocus: false });
  const catalog = useQuery({ queryKey: ["tool-catalog"], queryFn: getToolCatalog, staleTime: 30_000 });
  const registered = endpoints.data?.processors ?? [];
  const all = setup.data ? processorChecks(setup.data, registered, catalog.data?.methods ?? [], "") : [];
  const processors = extension && setup.data ? processorChecks(setup.data, registered, catalog.data?.methods ?? [], extension) : all;
  const matching = processors.filter(row => scope === "all" || row.scopes?.includes(scope));
  const serviceRows = (checks: Check[]) => !intake ? checks : checks.map(check => {
    if (check.configure.startsWith("/admin/processors/")) {
      return { ...check, configure: check.configure + "?from=intake" + (scope === "all" ? "" : "&scope=" + encodeURIComponent(scope)) };
    }
    if (check.configure === "/services#service-controls") return { ...check, configure: "/intake/advanced#service-controls" };
    return check;
  });
  return <Stack spacing={1.5} maxWidth={1100} mx="auto" sx={{ containerType: "inline-size", pb: intake ? 0 : 4 }}>
    <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap"
      sx={{ "& a": { color: "secondary.main", textTransform: "none", fontWeight: 600 } }}>
      <Typography component={intake ? "h2" : "h1"} variant={intake ? "h6" : "h5"} fontWeight={700}>Services</Typography>
      <IconButton size="small" aria-label="About service tests" aria-expanded={help} onClick={() => setHelp(value => !value)}><HelpOutline fontSize="small" /></IconButton>
      <TextField select size="small" label="Processor scope" value={scope} sx={{ minWidth: 155 }}
        onChange={e => changeScope(e.target.value)}>
        <MenuItem value="all">All scopes</MenuItem>
        {Object.entries(scopeNames).map(([id, label]) => <MenuItem key={id} value={id}>{label}</MenuItem>)}
      </TextField>
      {extension && <Chip label={extension} size="small" onDelete={() => changeScope(scope)} />}
      {!intake && <>
        <Button component={Link} to={advanced ? "/intake/advanced" : "/intake"} sx={{ ml: "auto" }}>Intake &amp; Setup</Button>
        <ProcessingOptions />
        <Button component={Link} to={QUEUE_ACTIVITY_PATH}>Queue</Button>
      </>}
    </Stack>
    {intake && <Typography variant="body2" color="text.secondary">
      Test the processors and models you plan to use. Tests use samples and may incur provider charges. Your files stay in the library.
    </Typography>}
    {help && <Alert severity="info">Processors are grouped by their API contract. Wiki tools use Enrichers to create articles. Summarize uses Synthesizers.
      {" "}Select a model on a processor row to override it. <b>Use default</b> follows future changes in Intake &amp; Setup.
      {" "}<b>Connected</b> means OSII can reach the endpoint. <b>Test</b> runs a small sample or a model request without sending your files.
      Scope and format filter the processor list. Queue checks prerequisites such as saved text. Health and descriptor checks only verify the service.</Alert>}
    {(setup.isFetching || endpoints.isFetching || catalog.isFetching) && <LinearProgress />}
    {[setup, endpoints, catalog].map((query, index) => query.error && <Alert key={index} severity="error"
      action={<Button onClick={() => void query.refetch()}>Retry</Button>}>{query.error.message}</Alert>)}
    {setup.data && <>
      <Box id="processors-heading" sx={{ scrollMarginTop: 80 }}>
        <ServiceSection title="Processors" checks={serviceRows(matching)} empty="No matching processors." action={<RegisterProcessor intake={intake} />} />
      </Box>
      <ServiceSection title="Model connections" checks={modelChecks(setup.data)} empty="No models connected." />
      {scope === "all" && <ServiceSection title="Other endpoints" checks={serviceRows(otherChecks(setup.data, all))} />}
      {scope === "all" && setup.data.services?.length > 0 && <ServiceControls data={setup.data} />}
    </>}
  </Stack>;
}
