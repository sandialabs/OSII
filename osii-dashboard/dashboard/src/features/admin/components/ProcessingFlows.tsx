import { activeEmbedder } from "../../../domain/workflow";
import { useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, FormControlLabel, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, LinearProgress, MenuItem, Paper, Stack, TextField, Tooltip, Typography } from "@mui/material";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import ArrowDownwardOutlined from "@mui/icons-material/ArrowDownwardOutlined";
import ArrowUpwardOutlined from "@mui/icons-material/ArrowUpwardOutlined";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { libraryKey } from "../../../api/librarySession";
import { acceptsFileText, methodLabel } from "../../../domain/processorActions";
import { apiJson } from "../../../api/client";
import { getSetupSummary } from "../../../api/queue";
import { PageBreadcrumbs } from "../../../components/workbench/PageBreadcrumbs";
import { FlowSteps, flowEnricherLabel, useProcessingFlows, type ProcessingFlow } from "../../queue/components/ProcessingFlowSelect";
import { flowTestStatus } from "../../../domain/processingFlowTests";
import { FlowTest, useFlowTesting } from "../../queue/components/FlowTest";
import type { CapabilityReadiness } from "../../../api/types";

const setupFlows = "/intake/advanced#flows";
export const flowPath = (id: string) => "/admin/processing-flows/" + encodeURIComponent(id);
const processorPath = (id: string, flow: string, fromIntake: boolean) => "/admin/processors/" + encodeURIComponent(id)
  + "?" + new URLSearchParams({ flow, ...(fromIntake ? { from: "intake" } : {}) });
type Rule = ProcessingFlow["routes"][number];

function fileTypes(input: string) {
  return [...new Set(input.toLowerCase().split(/[,\s]+/).filter(Boolean).map(value =>
    value === "*" ? value : "." + value.replace(/^\*?\./, "")))];
}

export function ProcessingFlows({ onSelect }: { onSelect: (id: string) => void }) {
  const query = useProcessingFlows();
  const [help, setHelp] = useState(false);
  return <Paper id="processing-flows" variant="outlined" sx={{ p: 2, scrollMarginTop: 80 }}>
    <Stack spacing={1}>
      <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
        <Typography component="h2" variant="h6" fontWeight={700}>Processing flows</Typography>
        <IconButton aria-label="About processing flows" onClick={() => setHelp(true)}><HelpOutlineIcon /></IconButton>
        <Button component={Link} sx={{ ml: "auto" }} variant="outlined" color="secondary" to={flowPath("new") + "?create=1&from=intake"}>New flow</Button>
      </Stack>
      <Typography variant="body2">Each flow chooses a reader by file type and defines what happens to the text. Use a flow to review and test it in Intake.</Typography>
      {query.isError && <Alert severity="error">{query.error.message}</Alert>}
      {query.data?.flows.map(flow => {
        const status = flowTestStatus(flow.test);
        return <Stack key={flow.id} direction="row" alignItems="center" justifyContent="space-between" gap={1} flexWrap="wrap" sx={{ borderTop: 1, borderColor: "divider", pt: 1 }}>
          <Stack spacing={.5} sx={{ flex: "1 1 350px", minWidth: 0, overflowWrap: "anywhere" }}><Typography fontWeight={700}>{flow.name}</Typography>
            {flow.description && <Typography variant="body2" color="text.secondary">{flow.description}</Typography>}
            <FlowSteps flow={flow} />
          </Stack>
          <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
            <Chip size="small" color={status.color} label={status.label} />
            <Button component={Link} color="secondary" to={flowPath(flow.id)} aria-label={"Edit " + flow.name}>Edit</Button>
            <Button component={Link} color="secondary" variant="outlined" to="/intake/advanced"
              onClick={() => onSelect(flow.id)} aria-label={"Use " + flow.name}>Use flow</Button>
          </Stack>
        </Stack>;
      })}
    </Stack>
  <Dialog open={help} onClose={() => setHelp(false)} fullWidth maxWidth="sm">
    <DialogTitle>Processing flows</DialogTitle>
    <DialogContent>
      <Stack spacing={1.5}>
        <Typography>The Extractor reads the first matching file type. OSII tries backup readers in order. Put a catch-all rule (<code>*</code>) last.</Typography>
        <Typography>Three optional processors can use the saved text independently. A Synthesizer summarizes it, an Enricher can analyze it or write a wiki, and an Embedder powers search.</Typography>
        <Typography>Test sample uses bundled examples. Queue shows results for your own files. Editing a flow leaves queued jobs unchanged.</Typography>
      </Stack>
    </DialogContent>
    <DialogActions><Button onClick={() => setHelp(false)}>Close</Button></DialogActions>
  </Dialog>
  </Paper>;
}

export function ProcessingFlowPage() {
  const { flowId } = useParams();
  const [search] = useSearchParams();
  const fromIntake = search.get("from") === "intake";
  const flows = useProcessingFlows();
  const setup = useQuery({ queryKey: ["admin", "setup"], queryFn: getSetupSummary });
  const creating = flowId === "new" && search.get("create") === "1";
  const basic = flows.data?.flows.find(item => item.id === "bundled");
  const flow: ProcessingFlow | undefined = creating && basic ? {
    ...basic, id: "", name: "", description: "", test: null, fingerprint: "",
    routes: [{ name: "File type", extensions: [], extractor: "" }],
    run_synthesis: false, run_enrichment: false, build_embeddings: false,
  } : flows.data?.flows.find(item => item.id === flowId);
  const readiness = setup.data?.readiness;
  const embedderId = readiness?.defaults.embedder;
  const embedder = activeEmbedder(readiness);
  return <Stack spacing={2} sx={{ maxWidth: 1000, mx: "auto", pb: 5,
    "& .MuiButton-root": { textTransform: "none" },
    "& .MuiButton-textPrimary, & .MuiButton-outlinedPrimary, & .MuiLink-root": { color: "secondary.main" },
  }}>
    <PageBreadcrumbs parents={[
      { label: "Intake & Setup", to: "/intake/advanced" },
      { label: "Processing flows", to: setupFlows },
    ]} current={creating ? "New flow" : flow?.name ?? "Flow"} />
    {(flows.isPending || setup.isPending) && <LinearProgress aria-label="Loading flow" />}
    {flows.isError || setup.isError ? <Alert severity="error">{flows.error?.message || setup.error?.message}</Alert>
      : flows.isSuccess && !flow ? <Alert severity="info">This flow is unavailable.</Alert> : null}
    {flow && readiness && <FlowEditor key={flow.id} flow={flow} readers={readiness.extractors}
      synthesizers={readiness.synthesizers.filter(acceptsFileText)} enrichers={readiness.enrichers.filter(acceptsFileText)}
      embedder={embedder?.model || embedder?.display_name || embedderId || "No model selected"} fromIntake={fromIntake} />}
  </Stack>;
}

function FlowEditor({ flow, readers, synthesizers, enrichers, embedder, fromIntake }: {
  flow: ProcessingFlow; readers: CapabilityReadiness[]; synthesizers: CapabilityReadiness[];
  enrichers: CapabilityReadiness[]; embedder: string; fromIntake: boolean;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const creating = !flow.id;
  const [draft, setDraft] = useState(flow);
  const [ruleIndex, setRuleIndex] = useState(0);
  const [editingTypes, setEditingTypes] = useState<string>();
  const [saving, setSaving] = useState(false);
  const busy = useFlowTesting(flow.id) || saving;
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  // Sample reports refresh independently of editable settings.
  const changed = JSON.stringify({ ...draft, test: undefined }) !== JSON.stringify({ ...flow, test: undefined });
  const processorLabel = (id?: string) => [...readers, ...synthesizers, ...enrichers].find(item => item.id === id || item.aliases?.includes(id || ""))?.display_name || id || "Endpoint";
  const save = async (id: string) => {
    setSaving(true); setError("");
    try {
      const saved = await apiJson<{ flow: ProcessingFlow; warnings: string[] }>("/api/processing-flows/" + encodeURIComponent(id), { method: "PUT", json: draft });
      setDraft(saved.flow); setWarnings(saved.warnings);
      await client.invalidateQueries({ queryKey: ["processing-flows"] });
      if (fromIntake) {
        try { sessionStorage.setItem(libraryKey("osii:intake-flow"), id); } catch { /* The flow is still saved. */ }
      }
      if (id !== flow.id) navigate(flowPath(id) + (fromIntake ? "?from=intake" : ""), { replace: creating });
    } catch (error) { setError((error as Error).message); }
    finally { setSaving(false); }
  };
  const rule = draft.routes[ruleIndex];
  const changeRule = (change: Partial<Rule>) => setDraft(current => ({
    ...current, routes: current.routes.map((item, index) => index === ruleIndex ? { ...item, ...change } : item),
  }));
  const reorder = (offset: number) => {
    const routes = [...draft.routes];
    [routes[ruleIndex], routes[ruleIndex + offset]] = [routes[ruleIndex + offset], routes[ruleIndex]];
    setDraft({ ...draft, routes }); setRuleIndex(ruleIndex + offset);
  };
  const chain = [rule.extractor, ...(rule.fallbacks ?? [])];
  const capabilities = (id: string) => {
    const reader = readers.find(item => item.id === id || item.aliases?.includes(id));
    return reader?.descriptor?.capabilities ?? reader?.capabilities;
  };
  const supports = (id: string, extensions = rule.extensions) => {
    const accepted = capabilities(id)?.file_extensions?.map(ext => ext.toLowerCase()) ?? [];
    if (!accepted.length) return !creating;
    return accepted.includes("*") || extensions.every(ext => accepted.includes(ext.toLowerCase()));
  };
  const usable = draft.name.trim() && draft.routes.every(item =>
    item.name.trim() && item.extensions.length && item.extractor &&
    [item.extractor, ...(item.fallbacks ?? [])].every(id => supports(id, item.extensions)));
  const configure = (id: string) => !creating && id && <Button size="small" component={Link} to={processorPath(id, flow.id, fromIntake)}>Settings</Button>;
  const selections = [
    ["synthesizer_name", "run_synthesis", "synthesizer", synthesizers],
    ["enricher_name", "run_enrichment", "enricher", enrichers],
  ] as const;
  const toggle = (key: "run_synthesis" | "run_enrichment" | "build_embeddings", kind: string) =>
    <FormControlLabel sx={{ m: 0, ml: -1 }} control={<Checkbox color="secondary" size="small" checked={draft[key]}
      onChange={event => setDraft({ ...draft, [key]: event.target.checked })} />}
      label={<Typography fontWeight={700}>{kind[0].toUpperCase() + kind.slice(1)}</Typography>} />;
  return <Stack spacing={2}>
    <Stack direction="row" alignItems="center" justifyContent="space-between" flexWrap="wrap" gap={1}>
      <Typography component="h1" variant="h5" fontWeight={750}>{creating ? "New flow" : flow.name}</Typography>
      <Button component={Link} to={fromIntake ? "/intake/advanced" : setupFlows}>{fromIntake ? "Back to intake" : "Back to flows"}</Button>
    </Stack>
    {error && <Alert severity="error">{error}</Alert>}
    {warnings.length > 0 && <Alert severity="warning">{warnings.join(" ")}</Alert>}
    <Stack direction={{ xs: "column", sm: "row" }} gap={1}>
      <TextField size="small" placeholder="Project notes" label="Flow name" value={draft.name} onChange={event => setDraft({ ...draft, name: event.target.value })} />
      <TextField size="small" fullWidth label="Description" value={draft.description ?? ""} onChange={event => setDraft({ ...draft, description: event.target.value })} />
    </Stack>
    <Paper component="section" variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={1.5}>
        <Typography component="h2" variant="h6">Flowchart</Typography>
        <Typography fontWeight={700}>Extractor</Typography>
        <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
          <TextField select size="small" label="File-type rule" value={ruleIndex} onChange={event => setRuleIndex(Number(event.target.value))} sx={{ minWidth: 190 }}>
            {draft.routes.map((item, index) => <MenuItem key={index} value={index}>{index + 1}. {item.name}</MenuItem>)}
          </TextField>
          <Tooltip title="Try this file-type rule sooner"><span><IconButton size="small" aria-label="Move rule earlier" disabled={ruleIndex === 0} onClick={() => reorder(-1)}><ArrowUpwardOutlined fontSize="small" /></IconButton></span></Tooltip>
          <Tooltip title="Try this file-type rule later"><span><IconButton size="small" aria-label="Move rule later" disabled={ruleIndex + 1 === draft.routes.length} onClick={() => reorder(1)}><ArrowDownwardOutlined fontSize="small" /></IconButton></span></Tooltip>
          <Button size="small" disabled={draft.routes.length >= 32} onClick={() => {
            const name = "rule-" + Date.now();
            setDraft({ ...draft, routes: [...draft.routes, { name, extensions: [], extractor: "" }] });
            setRuleIndex(draft.routes.length);
          }}>Add rule</Button>
          <Button size="small" disabled={draft.routes.length === 1} onClick={() => {
            setDraft({ ...draft, routes: draft.routes.filter((_, index) => index !== ruleIndex) });
            setRuleIndex(Math.max(0, ruleIndex - 1));
          }}>Remove rule</Button>
        </Stack>
        <Stack direction={{ xs: "column", sm: "row" }} gap={1}>
          <TextField size="small" label="Rule name" value={rule.name} onChange={event => changeRule({ name: event.target.value })} />
          <TextField size="small" fullWidth label="Allowed file types" value={editingTypes ?? rule.extensions.join(", ")}
            placeholder=".pdf, .txt" helperText="Enter one or more extensions, separated by commas."
            onBlur={() => setEditingTypes(undefined)}
            onChange={event => {
              setEditingTypes(event.target.value);
              const extensions = fileTypes(event.target.value);
              const suggested = readers.find(item => item.available && capabilities(item.id)?.file_extensions?.length
                && supports(item.id, extensions) && !rule.fallbacks?.includes(item.id));
              const suggest = !rule.extractor || (creating && !supports(rule.extractor, extensions));
              changeRule({ extensions, ...(suggest && extensions.length ? { extractor: suggested?.id ?? "" } : {}) });
            }} />
        </Stack>
        {rule.extensions.length > 0 && !readers.some(item => supports(item.id)) &&
          <Alert severity="info">No reader supports all these file types. <Link to="/services#processors-heading" target="_blank">Register a reader in Services</Link></Alert>}
        {chain.some(id => id && !supports(id)) && <Alert severity="warning">Choose a reader that supports all the listed file types.</Alert>}
        {chain.map((id, index) => <Stack direction="row" alignItems="center" gap={1} key={index}>
          <TextField select fullWidth size="small" label={index === 0 ? "Read text" : "If the previous reader fails"} value={id}
            onChange={event => index === 0 ? changeRule({ extractor: event.target.value })
              : changeRule({ fallbacks: chain.slice(1).map((item, i) => i === index - 1 ? event.target.value : item) })}>
            {[...new Set([id, ...readers.map(item => item.id)])].map(option => <MenuItem key={option} value={option}
              disabled={!option || !supports(option) || (option !== id && chain.includes(option))}>{option ? processorLabel(option) : "Select a reader"}</MenuItem>)}
          </TextField>
          {configure(id)}
          {index > 0 && <Button size="small" onClick={() => changeRule({ fallbacks: chain.slice(1).filter((_, i) => i !== index - 1) })}>Remove</Button>}
        </Stack>)}
        <Button size="small" sx={{ alignSelf: "start" }} disabled={!rule.extractor || !readers.some(item => supports(item.id) && !chain.includes(item.id))}
          onClick={() => {
            const reader = readers.find(item => supports(item.id) && !chain.includes(item.id));
            if (reader) changeRule({ fallbacks: [...chain.slice(1), reader.id] });
          }}>Add backup reader</Button>
        <Stack direction="row" alignItems="center" justifyContent="center" gap={1}>
          <ArrowDownwardOutlined color="action" fontSize="small" />
          <Chip label="Saved text" variant="outlined" />
        </Stack>
        <Stack direction={{ xs: "column", md: "row" }} gap={1} aria-label="Processes that use saved text">
          {selections.map(([key, flag, kind, choices]) => {
            const selected = choices.find(item => item.id === draft[key] || item.aliases?.includes(draft[key]));
            const label = kind === "enricher" && !selected?.descriptor && draft[key] === flow[key]
              ? flowEnricherLabel(flow) : methodLabel(kind, selected);
            return <Paper key={key} variant="outlined" sx={{ p: 1.5, pt: .5, flex: 1, minWidth: 0 }}>
              {toggle(flag, kind)}
              <TextField select fullWidth size="small" sx={{ mt: 1 }} disabled={!draft[flag]}
                label={label} value={draft[key]} onChange={event => setDraft({ ...draft, [key]: event.target.value })}>
                {!selected && <MenuItem value={draft[key]} disabled>{draft[key]}</MenuItem>}
                {choices.map(item => <MenuItem key={item.id} value={item === selected ? draft[key] : item.id}>
                  {item.display_name || item.id}
                </MenuItem>)}
              </TextField>
              {draft[flag] && configure(draft[key])}
            </Paper>;
          })}
          <Paper variant="outlined" sx={{ p: 1.5, pt: .5, flex: 1, minWidth: 0 }}>
            {toggle("build_embeddings", "embedder")}
            <TextField fullWidth size="small" sx={{ mt: 1 }} label="AI-powered search" value={embedder}
              disabled={!draft.build_embeddings} slotProps={{ input: { readOnly: true } }} />
            {draft.build_embeddings && <Button size="small" component={Link} to="/intake/advanced#models">Embedding model</Button>}
          </Paper>
        </Stack>
      </Stack>
    </Paper>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
      <Button variant="contained" color="secondary" disabled={busy || !changed || !usable} onClick={() => void save(creating ? "custom-" + Date.now() : flow.id)}>Save flow</Button>
      {!creating && <>
      <Button disabled={busy || !usable} onClick={() => void save("custom-" + Date.now())}>Save as new flow</Button>
      <FlowTest key={flow.fingerprint} flow={flow} busy={busy} changed={changed} processorLabel={processorLabel} />
      {!fromIntake && <Button component={Link} to="/intake/advanced" onClick={() => sessionStorage.setItem(libraryKey("osii:intake-flow"), flow.id)}>Use in intake</Button>}
      </>}
    </Stack>
  </Stack>;
}
