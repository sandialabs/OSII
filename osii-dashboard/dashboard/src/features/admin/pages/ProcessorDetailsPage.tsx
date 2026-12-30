import { methodLabel } from "../../../domain/processorActions";
import { useState } from "react";
import { useRefreshServices } from "../components/ServiceControls";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle,
  Divider, IconButton, LinearProgress, Paper, Stack, TextField, Typography,
} from "@mui/material";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import {
  checkProcessorEndpoint, controlCapabilityService, deleteProcessorEndpoint,
  getCapabilityServiceLogs, getProcessorSettings, getSetupSummary,
  listProcessorEndpoints, saveProcessorSettings, updateProcessorEndpoint,
} from "../../../api/queue";
import type { ProcessorConfigProperty, ProcessorEndpoint } from "../../../api/types";
import { apiJson } from "../../../api/client";
import { ProcessorModels } from "../components/ProcessorModels";
import { flowTestError, type FlowTestAttempt } from "../../../domain/processingFlowTests";
import { PageBreadcrumbs } from "../../../components/workbench/PageBreadcrumbs";
import { ProcessorConfigInput } from "../../queue/components/ProcessorConfigInput";
import { ProcessorStartupSettings } from "../components/ProcessorStartupSettings";
import { ServiceRow } from "../components/ServiceRow";
import { matchingEndpoint } from "../processorDetails";

const SETUP_PATH = "/intake/advanced";
const emptySettings: Record<string, unknown> = {};
type RunAction = (action: () => Promise<string | void>) => Promise<void>;

function RuntimeSettings({ id, saved, properties, busy, run }: {
  id: string;
  saved: Record<string, unknown>;
  properties: Record<string, ProcessorConfigProperty>;
  busy: boolean;
  run: RunAction;
}) {
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  return <Paper variant="outlined" component="form" aria-labelledby="processing-settings-heading" sx={{ p: 2 }} onSubmit={event => {
    event.preventDefault();
    void run(async () => {
      await saveProcessorSettings(id, { ...saved, ...draft });
      setDraft({});
      return "Processor settings saved.";
    });
  }}>
    <Stack spacing={1.5}>
      <Typography variant="h6" component="h2" id="processing-settings-heading">Processing settings</Typography>
      {Object.entries(properties).map(([name, property]) => <ProcessorConfigInput key={name} name={name} property={property}
        value={draft[name] ?? saved[name] ?? property.default} onChange={value => setDraft(current => ({ ...current, [name]: value }))} />)}
      <Button type="submit" variant="contained" disabled={busy || !Object.keys(draft).length} sx={{ alignSelf: "start" }}>Save settings</Button>
    </Stack>
  </Paper>;
}

function EndpointSettings({ endpoint, busy, run }: {
  endpoint: ProcessorEndpoint;
  busy: boolean;
  run: RunAction;
}) {
  const [address, setAddress] = useState(endpoint.base_url);
  const editable = !endpoint.built_in;
  const changed = address.trim() !== endpoint.base_url;

  return <Paper variant="outlined" component="form" sx={{ p: 2 }} onSubmit={event => {
    event.preventDefault();
    void run(async () => {
      await updateProcessorEndpoint(endpoint.id, {
        base_url: editable ? address.trim() : undefined, preserve_processor: true,
      });
      return "Connection settings saved.";
    });
  }}>
    <Stack spacing={1.5}>
      <Typography variant="h6" component="h2">Service connection</Typography>
      {editable
        ? <TextField size="small" label="Processor address" type="url" required value={address} onChange={event => setAddress(event.target.value)} />
        : <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>{endpoint.base_url}</Typography>}
      {endpoint.model_error && <Alert severity="warning">{endpoint.model_error}</Alert>}
      {editable && <Button type="submit" variant="contained" disabled={busy || !changed} sx={{ alignSelf: "start" }}>Save connection</Button>}
    </Stack>
  </Paper>;
}

export function ProcessorDetailsPage() {
  const { processorId, registrationId } = useParams();
  const refreshServices = useRefreshServices();
  const navigate = useNavigate();
  const [search] = useSearchParams();
  const flowId = search.get("flow");
  const fromIntake = search.get("from") === "intake";
  const scope = search.get("scope");
  const services = fromIntake
    ? SETUP_PATH + (scope ? "?scope=" + encodeURIComponent(scope) : "") + "#services"
    : "/services#processors-heading";
  const back = flowId ? "/admin/processing-flows/" + encodeURIComponent(flowId) + (fromIntake ? "?from=intake" : "") : services;
  const setup = useQuery({ queryKey: ["admin", "setup"], queryFn: getSetupSummary });
  const endpoints = useQuery({ queryKey: ["admin", "processors"], queryFn: listProcessorEndpoints });
  const settings = useQuery({ queryKey: ["admin", "processor-settings"], queryFn: getProcessorSettings });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ severity: "error" | "success"; text: string } | null>(null);
  const [help, setHelp] = useState(false);
  const [logs, setLogs] = useState<string[] | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const readiness = setup.data?.readiness;
  const entries = readiness ? [...readiness.extractors, ...readiness.synthesizers, ...readiness.embedders, ...readiness.enrichers] : [];
  const registration = endpoints.data?.processors.find(endpoint => endpoint.id === registrationId);
  const item = registration
    ? entries.find(candidate => candidate.id === registration.processor_id && candidate.base_url === registration.base_url)
    : entries.find(candidate => candidate.id === processorId);
  const endpoint = registration ?? (item && matchingEndpoint(item, endpoints.data?.processors ?? []));
  const id = endpoint?.processor_id ?? item?.id ?? endpoint?.id ?? "";
  const name = item?.display_name ?? endpoint?.display_name;
  const removalAction = endpoint?.built_in ? "Disable" : "Remove";
  const address = endpoint?.base_url ?? item?.base_url;
  const processorKind = item?.kind ?? endpoint?.kind;
  const capabilities = item?.descriptor?.capabilities ?? item?.capabilities ?? endpoint?.capabilities;
  const schema = item?.config_schema ?? item?.descriptor?.config_schema ?? endpoint?.config_schema;
  const properties = Object.fromEntries(Object.entries(schema?.properties ?? {}).filter(([, prop]) => prop.format !== "table-column" && prop.format !== "inline"));
  const service = address ? setup.data?.services.reduce<typeof setup.data.services[number] | undefined>((match, candidate) => {
    const url = candidate.url.replace(/\/$/, "");
    return url && (address === url || address.startsWith(url + "/")) && url.length > (match?.url.length ?? 0) ? candidate : match;
  }, undefined) : undefined;
  const origin = item?.origin;
  const manifest = origin?.manifest ?? endpoint?.manifest;
  const implementation = origin?.implementation ?? endpoint?.implementation;
  const loading = setup.isPending || endpoints.isPending;
  const loadError = (registrationId ? endpoints.error : setup.error)?.message;

  const run: RunAction = async action => {
    setBusy(true);
    setNotice(null);
    try {
      const message = await action();
      if (message) setNotice({ severity: "success", text: message });
      await refreshServices();
    } catch (error) {
      setNotice({ severity: "error", text: (error as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const check = () => void run(async () => {
    const kind = endpoint?.kind ?? item?.kind;
    if (kind) {
      const result = await apiJson<{ results: FlowTestAttempt[] }>("/api/intake/preflight", {
        method: "POST", json: { processors: [{ name: id, kind }] },
      });
      const test = result.results[0];
      if (test?.ok !== true) throw new Error(test ? flowTestError(test) : "No test result was returned.");
      return "Sample operation passed.";
    }
    if (!endpoint) throw new Error("This processor has no configured endpoint.");
    const result = await checkProcessorEndpoint(endpoint.id, true);
    if (!result.ok) throw new Error(result.detail);
    return "Processor is reachable.";
  });

  return <Stack spacing={2} sx={{ maxWidth: 780, mx: "auto" }}>
    <PageBreadcrumbs parents={[
      { label: "Intake & Setup", to: SETUP_PATH },
      { label: flowId ? "Processing flow" : "Services", to: back },
    ]} current={name ?? processorId ?? registrationId ?? "Processor"} />
    {loading && !name && <LinearProgress aria-label="Loading processor" />}
    {!loading && !name && <Alert severity={loadError ? "error" : "warning"}>{loadError ?? "This processor is no longer listed in Services."}</Alert>}
    {name && <>
      <Stack component="header" spacing={0.5}>
        <Stack direction="row" alignItems="center" flexWrap="wrap" useFlexGap spacing={1}>
          <Typography variant="h5" component="h1" fontWeight={700}>{name}</Typography>
          <IconButton size="small" aria-label="About this processor" onClick={() => setHelp(true)}><HelpOutlineIcon fontSize="small" /></IconButton>
          {processorKind && <Chip size="small" label={processorKind[0].toUpperCase() + processorKind.slice(1) + (processorKind === "enricher" && !item?.descriptor ? "" : " · " + methodLabel(processorKind, item))} />}
          {endpoint?.enabled === false ? <Chip label="Disabled" size="small" /> : item &&
            <Chip size="small" variant="outlined" color={item.available ? "success" : "default"} label={item.available ? "Available" : "Unavailable"} />}
          <Button component={Link} to={back} sx={{ ml: "auto" }}>{flowId ? "Back to flow" : "Back to Services"}</Button>
        </Stack>
        {(item?.description || endpoint?.description) && <Typography color="text.secondary">{item?.description ?? endpoint?.description}</Typography>}
        {(item?.kind ?? endpoint?.kind) === "extractor" ? <Typography variant="body2">
          <strong>Accepted files</strong> · {capabilities?.file_extensions?.join(", ") || capabilities?.media_types?.join(", ") || "Types unreported"}
        </Typography> : <Typography variant="body2"><strong>Input</strong> · {item?.descriptor?.input_product === "table" ? "Saved table" : "Saved document text"}</Typography>}
      </Stack>
      {notice && <Alert severity={notice.severity} onClose={() => setNotice(null)} sx={{ overflowWrap: "anywhere" }}>{notice.text}</Alert>}
      {setup.data?.processor_models?.assignments[id] && <Paper variant="outlined" sx={{ p: 2 }}>
        <Typography component="h2" variant="h6">Models</Typography>
        <ProcessorModels id={id} name={name} models={setup.data.processor_models} disabled={busy} />
      </Paper>}
      {settings.isError && <Alert severity="error">{settings.error.message}</Alert>}
      {Object.keys(properties).length > 0 && settings.data &&
        <RuntimeSettings key={"runtime:" + id} id={id} saved={settings.data.settings[id] ?? emptySettings} properties={properties} busy={busy} run={run} />}
      {endpoint && <EndpointSettings key={JSON.stringify([endpoint.id, endpoint.base_url, endpoint.model_access?.bindings])} endpoint={endpoint}
        busy={busy} run={run} />}
      {!endpoint && address && <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>{address}</Typography>}
      <ProcessorStartupSettings key={"startup:" + id} processorId={id} service={service} />
      <Paper component="section" variant="outlined" sx={{ p: 2 }}>
        <Stack spacing={1}>
          <Typography variant="h6" component="h2">Status</Typography>
          {item?.detail && <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>{item.detail}</Typography>}
          {(endpoint?.enabled ?? item?.available) && <Button disabled={busy} sx={{ alignSelf: "start" }} onClick={check}>Test</Button>}
          {service && <><Divider /><ServiceRow service={service} busy={busy}
            onAction={action => void run(async () => { await controlCapabilityService(service.id, action); })}
            onLogs={setup.data?.service_control_available ? () => void run(async () => {
              const result = await getCapabilityServiceLogs(service.id);
              setLogs(result.lines);
            }) : undefined} /></>}
          {endpoint?.enabled && <Button color="error" size="small" disabled={busy} onClick={() => setConfirmRemove(true)} sx={{ alignSelf: "start" }}>
            {removalAction} registration
          </Button>}
          {endpoint?.built_in && !endpoint.enabled && <Button size="small" disabled={busy} sx={{ alignSelf: "start" }}
            onClick={() => void run(async () => {
              await updateProcessorEndpoint(endpoint.id, { enabled: true, preserve_processor: true });
              return "Processor enabled.";
            })}>Enable registration</Button>}
        </Stack>
      </Paper>
    </>}
    <Dialog open={help} onClose={() => setHelp(false)} fullWidth maxWidth="sm">
      <DialogTitle>About this processor</DialogTitle>
      <DialogContent><Stack spacing={1} sx={{ overflowWrap: "anywhere" }}>
        <Typography variant="body2">Processor <code>{id}</code></Typography>
        {implementation && <Typography variant="body2">Implementation <code>{implementation}</code></Typography>}
        {manifest && <Typography variant="body2">Module manifest <code>{manifest}</code></Typography>}
        {origin?.configuration_file && <Typography variant="body2">Configuration <code>{origin.configuration_file}</code></Typography>}
        <Typography variant="body2">Use <strong>Processing flows</strong> in Advanced intake to control which processors run and in what order.</Typography>
      </Stack></DialogContent>
      <DialogActions><Button onClick={() => setHelp(false)}>Close</Button></DialogActions>
    </Dialog>
    <Dialog open={logs !== null} onClose={() => setLogs(null)} fullWidth maxWidth="md">
      <DialogTitle>Service logs</DialogTitle>
      <DialogContent><Box component="pre" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{logs?.join("\n") || "No logs available."}</Box></DialogContent>
      <DialogActions><Button onClick={() => setLogs(null)}>Close</Button></DialogActions>
    </Dialog>
    <Dialog open={confirmRemove} onClose={() => setConfirmRemove(false)}>
      <DialogTitle>{removalAction} {name}?</DialogTitle>
      <DialogContent>Processing flows that use this registration will need a replacement.</DialogContent>
      <DialogActions>
        <Button disabled={busy} onClick={() => setConfirmRemove(false)}>Cancel</Button>
        <Button disabled={busy} color="error" onClick={() => {
          setConfirmRemove(false);
          if (endpoint) void run(async () => {
            await deleteProcessorEndpoint(endpoint.id);
            if (!endpoint.built_in) navigate(services);
            else return "Processor disabled.";
          });
        }}>{removalAction}</Button>
      </DialogActions>
    </Dialog>
  </Stack>;
}
