import { OpenAIAdvancedSettings } from "../../models/components/OpenAIAdvancedSettings";
import { ConnectionModelRow } from "../../models/components/ConnectionModelRow";
import { IntakeDefaults } from "./IntakeDefaults";
import { FormEvent, useEffect, useRef, useState } from "react";
import {
  Alert, Box, Button, Chip,
  Dialog, DialogActions, DialogContent, DialogTitle, Divider, FormControlLabel,
  IconButton, LinearProgress, MenuItem, Paper, Snackbar, Stack, Switch, TextField, Tooltip, Typography,
} from "@mui/material";
import type { AlertColor } from "@mui/material";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { serviceTestsKey } from "../serviceTests";

import {
  checkModelProvider,
  createModelProvider, deleteModelProvider, deleteModelProviderCredential,
  getOllamaPullStatus,
  getSetupSummary, listModelProviders, pullOllamaModel,
  saveModelProviderCredential,
} from "../../../api/queue";
import type {
  ModelProvider, SetupSummary,
  ModelProviderHealth, ModelPullJob, OllamaRecommendation,
} from "../../../api/types";

import { WorkflowProgress } from "../../../components/discovery/WorkflowProgress";
import type { WorkflowStepId } from "../../../domain/workflow";

import { SEARCH_INDEX_PATH } from "../../../utils/routes";
import { apiJson } from "../../../api/client";
import { type ModelOption } from "../../models/components/ModelPicker";
import { suggestedConnectionName, sameEndpoint, groupModelConnections } from "../../models/connectionName";
import { EndpointFields } from "../../models/components/EndpointFields";

const DEFAULT_EMBEDDING_MODEL = "all-minilm";
const DEFAULT_CHAT_MODEL = "llama3.2:1b";

function blankProvider(type: ModelProvider["type"]): ModelProvider {
  if (type === "openai") {
    return {
      id: "openai-compatible", type, base_url: "", enabled: true,
      priority: 10, embedding_model: "", synthesis_model: "",
      chat_model: "", credential_env: "OPENAI_API_KEY",
      default_chat: false, default_embedding: false,
    };
  }
  return {
    id: "ollama-local", type, base_url: "http://127.0.0.1:11434", enabled: true,
    priority: 100, embedding_model: DEFAULT_EMBEDDING_MODEL,
    synthesis_model: DEFAULT_CHAT_MODEL, chat_model: DEFAULT_CHAT_MODEL, credential_env: "",
    default_chat: false, default_embedding: false,
  };
}

function modelNameMatches(installed: string, requested: string): boolean {
  return installed === requested
    || installed === `${requested}:latest`
    || requested === `${installed}:latest`;
}

function ConnectionEndpointStatus({ provider, generation }: { provider: ModelProvider; generation?: number }) {
  const health = useQuery({
    queryKey: ["admin", "endpoint-health", provider.id, provider.type, provider.base_url, generation],
    queryFn: ({ signal }) => apiJson<{ models: ModelOption[] }>("/api/admin/model-providers/discover", {
      method: "POST", signal, json: { provider_id: provider.id, type: provider.type, base_url: provider.base_url },
    }),
    staleTime: 30_000, refetchInterval: 30_000, retry: false,
  });
  const label = health.isError ? "Endpoint unavailable" : health.data ? "Endpoint reachable" : "Checking endpoint…";
  const detail = health.isError ? (health.error instanceof Error ? health.error.message : "Connection check failed")
    : health.data ? `Model list checked ${new Date(health.dataUpdatedAt).toLocaleTimeString()}. Generation not tested.` : "Checking the endpoint’s model list.";
  return <Tooltip title={detail}><Chip size="small" tabIndex={0} aria-label={`${provider.id}: ${label}`} variant="outlined" color={health.isError ? "error" : health.data ? "success" : "default"} label={label} /></Tooltip>;
}

export function IntakeSettings({ panel }: { panel: "models" | "readiness" | "defaults" }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const setup = useQuery({
    queryKey: panel === "readiness" ? ["admin", "setup"] : ["service-summary"],
    queryFn: panel === "readiness" ? getSetupSummary : () => apiJson<SetupSummary>("/api/admin/setup?include_source=false"),
    refetchInterval: 30_000, refetchOnWindowFocus: false,
  });
  const providerData = useQuery({ queryKey: ["admin", "model-providers"], queryFn: listModelProviders, enabled: panel === "models", refetchInterval: 30_000 });

  const [notice, setNotice] = useState<{ text: string; severity: AlertColor; id: number } | null>(null);
  const notify = (text: string, severity: AlertColor = "success") => setNotice({ text, severity, id: Date.now() });

  const [connectionOpen, setConnectionOpen] = useState(false);
  const [editingMembers, setEditingMembers] = useState<ModelProvider[]>([]);
  const [editingProviderId, setEditingProviderId] = useState<string | null>(null);
  const [providerForm, setProviderForm] = useState<ModelProvider>(blankProvider("openai"));
  const [apiKey, setApiKey] = useState("");
  const [catalogQueried, setCatalogQueried] = useState(false);
  const [catalogModels, setCatalogModels] = useState<ModelOption[]>([]);
  useEffect(() => { setCatalogModels([]); setCatalogQueried(false); }, [connectionOpen, providerForm.base_url, providerForm.type]);
  useEffect(() => {
    if (!connectionOpen || !editingProviderId) return;
    const saved = providerData.data?.providers.find(p => p.id === editingProviderId);
    if (!saved || saved.base_url !== providerForm.base_url) return;
    let cancelled = false;
    void apiJson<{models: ModelOption[]}>("/api/admin/model-providers/discover", {method: "POST", json: {provider_id: saved.id, type: saved.type, base_url: saved.base_url}})
      .then(result => { if (!cancelled) {setCatalogModels(result.models); setCatalogQueried(true); setProviderHealth(current => ({...current, [saved.id]: {ok: true, models: result.models.map(m => m.id), model_details: [], missing_models: [], pull_commands: [], recommendations: []}})); setConnectionStatus("Saved · Connected");} })
      .catch(error => { if (!cancelled) {setConnectionStatus(`Saved · Check failed: ${(error as Error).message}`); notify((error as Error).message, "error");} });
    return () => { cancelled = true; };
  }, [connectionOpen, editingProviderId, providerForm.base_url]);
  const [providerHealth, setProviderHealth] = useState<Record<string, ModelProviderHealth>>({});
  const modelTestVersion = useRef(0);
  const [modelTests, setModelTests] = useState<Record<string, {ok: boolean; detail?: string; dimensions?: number}>>({});
  useEffect(() => { modelTestVersion.current += 1; setModelTests({}); }, [providerForm.base_url, apiKey, connectionOpen]);
  const [nameDirty, setNameDirty] = useState(false);
  const [nameEdited, setNameEdited] = useState(false);
  const [allowDuplicate, setAllowDuplicate] = useState(false);
  useEffect(() => { setAllowDuplicate(false); }, [providerForm.base_url, connectionOpen]);
  const friendlyName = nameEdited ? providerForm.display_name ?? "" : suggestedConnectionName(providerForm.base_url);
  const duplicateConnection = !editingProviderId ? providerData.data?.providers.find(p => p.type === providerForm.type && sameEndpoint(p.base_url, providerForm.base_url)) : undefined;
  const modelMembers = editingMembers.length ? editingMembers : [providerForm];
  const modelRows = modelMembers.flatMap(member => (["chat", "embedding"] as const).filter(capability => capability === "chat" ? Boolean(member.chat_model) : Boolean(member.embedding_model)).map(capability => ({member, capability})));
  for (const capability of ["chat", "embedding"] as const) if (!modelRows.some(row => row.capability === capability)) modelRows.push({member: providerForm, capability});
  const [connectionStatus, setConnectionStatus] = useState("");
  const [savingConnection, setSavingConnection] = useState(false);
  const [pullJobs, setPullJobs] = useState<Record<string, ModelPullJob>>({});
  const [modelHelp, setModelHelp] = useState(false);
  const refreshSetup = async () => {
    void queryClient.resetQueries({ queryKey: serviceTestsKey });
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["admin", "setup"] }),
      queryClient.invalidateQueries({ queryKey: ["admin", "processors"] }),
      queryClient.invalidateQueries({ queryKey: ["service-endpoints"] }),
      queryClient.invalidateQueries({ queryKey: ["admin", "model-providers"] }),
      queryClient.invalidateQueries({ queryKey: ["admin", "endpoint-health"] }),
      queryClient.invalidateQueries({ queryKey: ["intake", "readiness"] }),
      queryClient.invalidateQueries({ queryKey: ["quick-intake"] }),
      queryClient.invalidateQueries({ queryKey: ["service-summary"] }),
      queryClient.invalidateQueries({ queryKey: ["tool-catalog"] }),
      queryClient.invalidateQueries({ queryKey: ["processing-flows"] }),
    ]);
  };

  const copyConfigurationPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path);
      notify(`Copied configuration path: ${path}`, "success");
    } catch {
      notify(`Copy this path manually: ${path}`, "info");
    }
  };

  const newConnectionProvider = (type: ModelProvider["type"]) => {
    const existingOllama = type === "ollama"
      ? providerData.data?.providers.find((provider) => provider.type === "ollama")
      : undefined;
    const provider = blankProvider(type);
    if (existingOllama) provider.base_url = existingOllama.base_url;
    const existingIds = new Set(providerData.data?.providers.map((item) => item.id) ?? []);
    if (existingIds.has(provider.id)) {
      let suffix = 2;
      while (existingIds.has(`${provider.id}-${suffix}`)) suffix += 1;
      provider.id = `${provider.id}-${suffix}`;
    }
    if (type === "openai") provider.credential_env = `OSII_PROVIDER_${provider.id.toUpperCase().replace(/[^A-Z0-9]+/g, "_")}_API_KEY`;
    return provider;
  };
  const openNewConnection = () => {
    setNotice(null);
    setNameDirty(false);
    setNameEdited(false);
    setConnectionStatus("");
    setEditingMembers([]);
    setEditingProviderId(null);
    setProviderForm(newConnectionProvider("openai"));
    setApiKey("");
    setConnectionOpen(true);
  };
  const openExistingConnection = (provider: ModelProvider) => {
    const group = groupModelConnections(providerData.data?.providers || [provider]).find(group => group.members.some(member => member.id === provider.id));
    const primary = group?.primary || provider;
    setEditingMembers(group?.members || [provider]);
    setNotice(null);
    setNameDirty(false);
    setNameEdited(Boolean(group?.members.some(member => member.display_name) || primary.display_name));
    setConnectionStatus("Saved connection · Checking model catalog…");
    setEditingProviderId(primary.id);
    setProviderForm({...primary, display_name: group?.name || primary.display_name});
    setApiKey("");
    setConnectionOpen(true);
  };

  const followWorkflowStep = (step: WorkflowStepId) => {
    if (step === "embedding" || step === "language") {
      navigate("/intake/advanced#models");
    } else if (step === "extractor") {
      navigate("/intake/advanced#services");
    } else {
      navigate(step === "index" ? SEARCH_INDEX_PATH : step === "source" ? "/libraries?mode=advanced" : "/intake/advanced");
    }
  };

  const saveConnection = async (event: FormEvent) => {
    event.preventDefault();
    if (duplicateConnection && !allowDuplicate) return;
    setSavingConnection(true);
    setConnectionStatus("Saving…");
    setCatalogQueried(false);
    try {
      const saved = await createModelProvider({...providerForm, display_name: friendlyName});
      let primary = saved.provider;
      if (apiKey) {
        await saveModelProviderCredential(primary.id, apiKey);
        primary = (await listModelProviders()).providers.find(provider => provider.id === primary.id) || primary;
      }
      const members = [];
      for (const member of editingMembers.filter(member => member.id !== primary.id)) {
        const savedMember = await createModelProvider({...member, base_url: primary.base_url, display_name: friendlyName, credential_env: primary.credential_env, advanced: primary.advanced ?? {}});
        members.push(savedMember.provider);
      }
      setEditingMembers([primary, ...members]);
      setProviderForm(primary); setNameDirty(false); setEditingProviderId(primary.id);
      setModelTests({});
      setApiKey("");
      setConnectionStatus("Saved · Checking endpoint…");
      const catalog = await apiJson<{ models: ModelOption[] }>("/api/admin/model-providers/discover", {
        method: "POST", json: { provider_id: providerForm.id, type: providerForm.type, base_url: providerForm.base_url },
      });
      setCatalogModels(catalog.models); setCatalogQueried(true);
      setConnectionStatus("Saved · Connected");
      setProviderHealth(current => ({...current, [providerForm.id]: {ok: true, models: catalog.models.map(m => m.id), model_details: [], missing_models: [], pull_commands: [], recommendations: []}}));
      await refreshSetup();
    } catch (error) {
      setConnectionStatus(`Save/check failed: ${error instanceof Error ? error.message : "Unknown error"}`);
      setProviderHealth(current => ({...current, [providerForm.id]: {ok: false, models: [], model_details: [], missing_models: [], pull_commands: [], recommendations: [], detail: error instanceof Error ? error.message : "Connection check failed"}}));
      notify(error instanceof Error ? error.message : "Could not save the connection.", "error");
    } finally {
      setSavingConnection(false);
    }
  };

  const saveConnectionName = async () => {
    if (!editingProviderId) { notify("Save and check the endpoint first.", "info"); return; }
    setSavingConnection(true);
    try {
      const members = editingMembers.length ? editingMembers : [providerForm];
      for (const member of members) {
        const saved = providerData.data?.providers.find(provider => provider.id === member.id) || member;
        await createModelProvider({...saved, display_name: friendlyName});
      }
      setEditingMembers(current => current.map(member => ({...member, display_name: friendlyName})));
      setProviderForm(current => ({...current, display_name: friendlyName}));
      setNameEdited(true); setNameDirty(false);
      await refreshSetup();
      notify("Connection name saved.");
    } catch (error) { notify((error as Error).message, "error"); }
    finally { setSavingConnection(false); }
  };

  const selectConnectionModel = async (capability: "chat" | "embedding", model: string, member: ModelProvider = providerForm, save = true) => {
    const version = modelTestVersion.current;
    const source = member.id === providerForm.id ? providerForm : member;
    const selected = capability === "chat" ? {...source, chat_model: model, synthesis_model: model}
      : {...source, embedding_model: model};
    const updated = {...selected, display_name: nameEdited ? friendlyName : suggestedConnectionName(selected.base_url)};
    if (save) {
      if (updated.id === providerForm.id) setProviderForm(updated);
      setEditingMembers(current => current.map(item => item.id === updated.id ? updated : item));
    }
    setSavingConnection(true);
    try {
      if (save) await createModelProvider(updated);
      if (!model) { await refreshSetup(); return; }
      const result = await apiJson<{ok: boolean; detail?: string; dimensions?: number}>(`/api/admin/model-providers/${encodeURIComponent(updated.id)}/test-model`, {
        method: "POST", json: {model, capability},
      });
      if (version === modelTestVersion.current) setModelTests(current => ({...current, [`${updated.id}:${capability}:${model}`]: result}));
      await refreshSetup();
    } catch (error) { notify((error as Error).message, "error"); }
    finally { setSavingConnection(false); }
  };

  const forgetCredential = async (provider: ModelProvider) => {
    try {
      await deleteModelProviderCredential(provider.id);
      notify(`${provider.id}: saved API key removed.`);
      await refreshSetup();
      return true;
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not remove the saved key.", "error");
      return false;
    }
  };

  const removeConnection = async (provider: ModelProvider) => {
    const members = editingMembers.length ? editingMembers : [provider];
    if (!window.confirm(`Remove connection “${friendlyName}” and its saved model selections? Existing indexes remain on disk.`)) return;
    try {
      for (const member of members) await deleteModelProvider(member.id);
      setConnectionOpen(false); notify("Connection removed."); await refreshSetup();
    } catch (error) {notify((error as Error).message, "error");}
  };

  const installModel = async (provider: ModelProvider, recommendation: OllamaRecommendation) => {
    const key = `${provider.id}:${recommendation.model}`;
    try {
      let job = await pullOllamaModel(provider.id, recommendation.model);
      setPullJobs((current) => ({ ...current, [key]: job }));
      while (["queued", "running"].includes(job.status)) {
        await new Promise((resolve) => window.setTimeout(resolve, 750));
        job = await getOllamaPullStatus(provider.id, job.job_id);
        setPullJobs((current) => ({ ...current, [key]: job }));
      }
      if (job.status === "error") throw new Error(job.detail || "Ollama could not download the model.");
      const health = await checkModelProvider(provider.id);
      const installedName = health.models.find((model) => modelNameMatches(model, recommendation.model))
        ?? recommendation.model;
      const target = editingMembers.find(member => recommendation.capability === "embedding" ? member.embedding_model : member.chat_model) || provider;
      const updatedProvider = recommendation.capability === "embedding"
        ? { ...target, implicit: false, embedding_model: installedName }
        : { ...target, implicit: false, chat_model: installedName, synthesis_model: installedName };
      await createModelProvider(updatedProvider);
      setProviderForm((current) => current.id === updatedProvider.id ? { ...current, ...updatedProvider } : current);
      setEditingMembers(current => current.map(member => member.id === updatedProvider.id ? updatedProvider : member));
      const validatedHealth = await checkModelProvider(updatedProvider.id);
      setProviderHealth((current) => ({ ...current, [provider.id]: health, [updatedProvider.id]: validatedHealth }));
      const catalog = await apiJson<{models: ModelOption[]}>("/api/admin/model-providers/discover", {method: "POST", json: {provider_id: provider.id, type: provider.type, base_url: provider.base_url}});
      setCatalogModels(catalog.models); setCatalogQueried(true);
      const embeddingTest = validatedHealth.capabilities?.embedding;
      notify(recommendation.capability === "embedding"
        ? embeddingTest?.ok
          ? `${recommendation.display_name} is installed, selected, and ready. Build the AI-powered search index for saved files.`
          : `${recommendation.display_name} is installed and selected, but its embedding test failed: ${embeddingTest?.detail ?? "unknown error"}`
        : `${recommendation.display_name} is installed and selected for chat, summaries, and wikis.`,
      recommendation.capability === "embedding" && !embeddingTest?.ok ? "error" : "success");
      await refreshSetup();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Model download failed.", "error");
    }
  };

  const selectInstalledModel = async (
    provider: ModelProvider,
    recommendation: OllamaRecommendation,
    installedName: string,
  ) => {
    const target = editingMembers.find(member => recommendation.capability === "embedding" ? member.embedding_model : member.chat_model) || provider;
    const updatedProvider = recommendation.capability === "embedding"
      ? { ...target, implicit: false, embedding_model: installedName }
      : { ...target, implicit: false, chat_model: installedName, synthesis_model: installedName };
    try {
      await createModelProvider(updatedProvider);
      setProviderForm((current) => current.id === updatedProvider.id ? { ...current, ...updatedProvider } : current);
      setEditingMembers(current => current.map(member => member.id === updatedProvider.id ? updatedProvider : member));
      const health = await checkModelProvider(updatedProvider.id);
      setProviderHealth((current) => ({ ...current, [updatedProvider.id]: health }));
      notify(recommendation.capability === "embedding"
        ? `${recommendation.display_name} is selected. Build the AI-powered search index for saved files.`
        : `${recommendation.display_name} is selected for chat, summaries, and wikis.`);
      await refreshSetup();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not select the installed model.", "error");
    }
  };

  const [selecting, setSelecting] = useState("");
  const activateModel = async (provider: ModelProvider, role: "language" | "embedding", model: string) => {
    setSelecting(provider.id + ":" + role);
    try {
      await apiJson("/api/intake/quick-start/connect", { method: "POST", json: { provider_id: provider.id, role, model } });
      await refreshSetup();
      notify(`${model} is ready for ${role === "embedding" ? "AI-powered search" : "chat and summaries"}.`);
    } catch (error) {
      notify((error as Error).message, "error");
    } finally {
      setSelecting("");
    }
  };

  const data = setup.data;
  const requestedProvider = searchParams.get("provider");
  useEffect(() => {
    if (requestedProvider && providerData.data) {
      const provider = providerData.data.providers.find(item => item.id === requestedProvider);
      if (provider) openExistingConnection(provider);
      navigate("/intake/advanced#models", { replace: true });
    }
  }, [requestedProvider, providerData.data, navigate]);

  const configurationErrors = Object.entries(data?.configuration?.errors ?? {});
  const savedEndpointMatches = providerData.data?.providers.some(provider => provider.id === editingProviderId && provider.base_url === providerForm.base_url.replace(/\/$/, ""));
  const discoveredModels = catalogQueried ? catalogModels : (savedEndpointMatches ? providerHealth[providerForm.id]?.model_details ?? [] : []).map(model => ({ id: model.name, name: model.display_name || model.name, capabilities: model.capabilities || [] }));

  // Render feedback inside the active dialog when present, so its focus trap
  // and screen-reader boundary include the notification and its Close button.
  const renderNotice = () => (
    <Snackbar
      key={notice?.id} open={Boolean(notice)} anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
      autoHideDuration={notice?.severity === "success" ? 8000 : null}
      onClose={(_, reason) => { if (reason !== "clickaway") setNotice(null); }}
    >
      <Alert severity={notice?.severity ?? "info"} variant="filled" onClose={() => setNotice(null)} sx={{ width: "100%", maxWidth: 520, boxShadow: 4, overflowWrap: "anywhere" }}>
        {notice?.text}
      </Alert>
    </Snackbar>
  );

  return <Stack spacing={1.25}>
    {panel === "readiness" && <WorkflowProgress readiness={data?.readiness} checking={setup.isLoading} failed={setup.isError} onStep={followWorkflowStep} />}

    {!connectionOpen ? renderNotice() : null}
    {setup.isError ? <Alert severity="error"><strong>OSII&apos;s backend is not responding.</strong> Check that the library is running, then refresh this page.</Alert> : null}
    {configurationErrors.map(([file, detail]) => <Alert key={file} severity="error"><strong>{file}.toml was not loaded.</strong> {detail} OSII is continuing with the last valid configuration.</Alert>)}

    {panel === "models" && <Stack spacing={1.25}>
      <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={1}>
        <Typography variant="h6" fontWeight={700}>Model connections</Typography>
        <Button variant="contained" color="secondary" disabled={!providerData.data} onClick={openNewConnection}>Add connection</Button>
      </Stack>
      <Paper variant="outlined" sx={{ p: 2, borderRadius: 2 }}><Stack spacing={2} divider={<Divider flexItem />}>
        {groupModelConnections((data?.providers ?? []).filter(provider => provider.enabled && !(provider.type === "ollama" && provider.implicit))).map(group => <Stack key={group.primary.id} direction={{xs: "column", sm: "row"}} justifyContent="space-between" spacing={1} alignItems={{sm: "center"}}>
          <Stack spacing={.75} minWidth={0} flex={1}>
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
              <Typography variant="body2" fontWeight={700}>{group.name}</Typography>
              <ConnectionEndpointStatus provider={group.primary} generation={data?.configuration.generation} />
            </Stack>
            <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>{group.primary.base_url}</Typography>
            {group.members.flatMap(member => ([
              { role: "language", label: "Chat & writing", model: member.chat_model, active: member.default_chat },
              { role: "embedding", label: "AI-powered search", model: member.embedding_model, active: member.default_embedding },
            ] as const).map(({ role, label, model, active }) => model && (
              <Stack key={member.id + role} direction="row" alignItems="center" flexWrap="wrap" gap={1}>
                <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>{label} · {model}</Typography>
                {active ? <Chip size="small" label="Selected" color="secondary" variant="outlined" /> :
                  <Button size="small" color="secondary" disabled={Boolean(selecting)}
                    onClick={() => void activateModel(member, role, model)}>
                    {selecting === member.id + ":" + role ? "Testing…" : role === "embedding" ? "Use for search" : "Use for chat & writing"}
                  </Button>}
              </Stack>
            )))}
          </Stack>
          <Button size="small" color="secondary" disabled={Boolean(selecting)} onClick={() => openExistingConnection(group.primary)}>Configure</Button>
        </Stack>)}
        {!data?.providers?.some((provider) => provider.enabled && !(provider.type === "ollama" && provider.implicit)) ? <Typography variant="body2" color="text.secondary">{setup.isError ? "Connections unavailable" : !data ? "Loading connections…" : "No enabled connections"}</Typography> : null}
      </Stack></Paper>
    </Stack>}

    {panel === "defaults" && <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack spacing={2}>
        <IntakeDefaults path={data?.configuration?.files.processors} />
        {data?.configuration ? <Stack spacing={0.75}><Typography variant="body2" fontWeight={700}>Active configuration · {data.configuration.active_profile}</Typography><Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}><code>{data.configuration.directory}</code></Typography><Typography variant="body2" color="text.secondary">Development defaults to the checkout&apos;s ignored osii-data/config/ directory. Installed launchers use a writable profile workspace. OSII_CONFIG_DIR overrides either location. Originals and portable .osii artifacts are separate.</Typography>{Object.entries(data.configuration.files).map(([name, path]) => <Stack key={name} direction="row" spacing={1} alignItems="center"><Typography variant="caption" sx={{ overflowWrap: "anywhere", flex: 1 }}><code>{path}</code></Typography><Button size="small" sx={{ flexShrink: 0 }} onClick={() => void copyConfigurationPath(path)}>Copy path</Button></Stack>)}</Stack> : null}

      </Stack>
    </Paper>}

    <Dialog open={modelHelp} onClose={() => setModelHelp(false)} maxWidth="sm" fullWidth><DialogTitle>Endpoints and models</DialogTitle><DialogContent><Stack spacing={1.5}><Typography><strong>One connection, many models.</strong> A connection stores a server address and API key. Give it a service name, such as a word suggested from its URL. Each model keeps its own name below. Selecting another model does not require another connection.</Typography><Typography><strong>Endpoints can serve different functions.</strong> Language models generate chat, summaries, and wikis. Embedding models support AI-powered search. Other models may read images and pages or rank search results; using those functions also requires a compatible OSII processor.</Typography><Typography><strong>Choose a model suited to your task.</strong> Research the model and your provider’s documentation to understand its strengths, limitations, and supported functions. Appearing in a list does not guarantee that it will work; use <strong>Test</strong> to check it. Tests make small requests and may incur provider charges.</Typography><Typography><strong>What is Ollama?</strong> Ollama runs AI models on your computer and exposes an endpoint OSII can connect to. <a href="https://ollama.com/download" target="_blank" rel="noreferrer">Download Ollama</a>, install it, and open the app (or run <code>ollama serve</code>) before connecting OSII.</Typography><Typography><strong>Find a model:</strong> Browse the <a href="https://ollama.com/library" target="_blank" rel="noreferrer">Ollama model library</a> for available models, supported functions, sizes, and download instructions. Choose a local model that fits your computer’s memory. OSII does not restrict model choices.</Typography><Typography><strong>Get started:</strong> Follow the model’s download instructions (for example, <code>ollama pull model-name</code>), then use <strong>Save and check</strong> to refresh installed models. Select a language model for writing or an embedding model for AI-powered search, then <strong>Test</strong> it. See the <a href="https://docs.ollama.com/quickstart" target="_blank" rel="noreferrer">Ollama getting-started guide</a> for more help.</Typography></Stack></DialogContent><DialogActions><Button onClick={() => setModelHelp(false)}>Close</Button></DialogActions></Dialog>
    <Dialog open={connectionOpen} onClose={() => setConnectionOpen(false)} fullWidth maxWidth="sm"><Box component="form" sx={{display: "flex", flexDirection: "column", maxHeight: "90vh"}} onSubmit={(event) => void saveConnection(event)}>
      <DialogTitle sx={{display: "flex", alignItems: "center", justifyContent: "space-between"}}>{editingProviderId ? "Configure connection" : "Add connection"}<IconButton aria-label="About endpoints and models" onClick={() => setModelHelp(true)}><HelpOutlineIcon /></IconButton></DialogTitle><DialogContent>
      {connectionOpen ? renderNotice() : null}
      <Stack spacing={1.5} sx={{ pt: 0.5 }}>
        <Stack direction="row" spacing={1} alignItems="center"><TextField size="small" fullWidth label="Connection name" value={friendlyName} onChange={event => {setNameEdited(true); setNameDirty(true); setProviderForm(current => ({...current, display_name: event.target.value}));}} />{editingProviderId && nameDirty && <Button sx={{flexShrink: 0}} disabled={savingConnection} onClick={() => void saveConnectionName()}>Save name</Button>}</Stack>
        {connectionStatus && <Alert severity={connectionStatus.toLowerCase().includes("failed") ? "error" : "info"}>{connectionStatus}</Alert>}
        {!editingProviderId && <TextField select label="Connection" value={providerForm.type} disabled={Boolean(editingProviderId)} onChange={(event) => { setProviderForm(newConnectionProvider(event.target.value as ModelProvider["type"])); setApiKey(""); }}><MenuItem value="openai">OpenAI-compatible endpoint</MenuItem><MenuItem value="ollama">Ollama (local model server)</MenuItem></TextField>}
        <EndpointFields required baseUrl={providerForm.base_url} onBaseUrl={base_url => setProviderForm({ ...providerForm, base_url })}
          apiKey={apiKey} onApiKey={setApiKey} credentialPresent={providerForm.credential_present}
          credentialWritable={providerForm.credential_writable !== false} showCredential={providerForm.type !== "ollama"}
          urlHelp={providerForm.type === "ollama" ? "Ollama server address, such as http://localhost:11434." : "Use the OpenAI-compatible API base address."}
          credentialHelp={providerForm.credential_help} />
        {duplicateConnection && !allowDuplicate && <Alert severity="info"><strong>This endpoint is already connected</strong> as {duplicateConnection.display_name || duplicateConnection.id}.<Stack direction="row" spacing={1}><Button onClick={() => openExistingConnection(duplicateConnection)}>Use existing connection</Button><Button onClick={() => setAllowDuplicate(true)}>Create separate connection</Button></Stack></Alert>}
        {providerForm.type === "openai" && <OpenAIAdvancedSettings disabled={savingConnection}
          value={providerForm.advanced ?? {}}
          onChange={advanced => setProviderForm(current => ({ ...current, advanced }))} />}
        <Button type="submit" variant="contained" disabled={savingConnection || Boolean(duplicateConnection && !allowDuplicate)}>{savingConnection ? "Saving and checking…" : "Save and check"}</Button>
        {providerForm.credential_present && <Button size="small" onClick={() => void forgetCredential(providerForm).then(removed => { if (removed) {setProviderForm(current => ({...current, credential_present: false})); setModelTests({});} })}>Remove saved key</Button>}
        {catalogQueried && <>
        <Stack direction="row" justifyContent="space-between" alignItems="center"><Typography fontWeight={700}>Models from this connection</Typography><Typography variant="caption" color="text.secondary">{discoveredModels.length} available</Typography></Stack>
        {modelRows.map(({member, capability}) => {
          const model = capability === "chat" ? member.chat_model : member.embedding_model;
          return <ConnectionModelRow key={`${member.id}:${capability}`} label={capability === "chat" ? "Writing model" : "Embedding model"} help={capability === "chat" ? "Chat, summaries, and wikis" : "AI-powered search"} value={model} options={discoveredModels.filter(option => !option.capabilities.length || option.capabilities.includes(capability))} busy={savingConnection} result={modelTests[`${member.id}:${capability}:${model}`]} onChange={model => void selectConnectionModel(capability, model, member)} onTest={() => void selectConnectionModel(capability, model, member, false)} />;
        })}
        {providerForm.type === "ollama" ? <Box component="details"><Box component="summary" sx={{cursor: "pointer", fontWeight: 600}}>Download starter models</Box><Stack spacing={1} sx={{pt: 1}}>{(providerData.data?.ollama_recommendations ?? []).map((recommendation) => {
          const job = pullJobs[`${providerForm.id}:${recommendation.model}`];
          const active = job?.status === "queued" || job?.status === "running";
          const progress = job?.total ? Math.min(100, job.completed / job.total * 100) : undefined;
          const health = providerHealth[providerForm.id];
          const installedName = health?.models.find((model) => modelNameMatches(model, recommendation.model));
          const selectedName = recommendation.capability === "embedding"
            ? modelMembers.find(member => member.embedding_model)?.embedding_model || ""
            : providerForm.chat_model;
          const selected = Boolean(
            installedName
            && !providerForm.implicit
            && modelNameMatches(installedName, selectedName),
          );
          return <Paper key={recommendation.model} variant="outlined" sx={{ p: 1.25 }}><Stack spacing={0.5}><Stack direction="row" justifyContent="space-between" spacing={1}><Stack><Typography variant="body2" fontWeight={700}>{recommendation.display_name}</Typography><Typography variant="caption" color="text.secondary">{recommendation.model} · {recommendation.size_label} · {recommendation.publisher}</Typography></Stack>{installedName ? <Stack direction="row" spacing={0.75} alignItems="center"><Chip size="small" color="success" label={selected ? "Installed · selected" : "Installed"} />{!selected ? <Button size="small" variant="outlined" onClick={() => void selectInstalledModel(providerForm, recommendation, installedName)}>Use this model</Button> : null}</Stack> : <Button size="small" variant="outlined" disabled={active || !health} onClick={() => void installModel(providerForm, recommendation)}>{active ? "Downloading…" : health ? "Download" : "Checking…"}</Button>}</Stack>{active ? <LinearProgress variant={progress === undefined ? "indeterminate" : "determinate"} value={progress} /> : null}{job?.status === "error" ? <Typography variant="caption" color="error">{job.detail}</Typography> : null}{installedName && recommendation.capability === "embedding" ? <Typography variant="caption" color="text.secondary">Build the index to include existing documents in AI-powered search.</Typography> : null}</Stack></Paper>;
        })}</Stack></Box> : null}
        </>}
      </Stack></DialogContent><DialogActions sx={{justifyContent: "space-between"}}>{editingProviderId ? <Button color="error" disabled={savingConnection} onClick={() => {const saved = providerData.data?.providers.find(provider => provider.id === editingProviderId); if (saved) void removeConnection(saved);}}>Remove connection</Button> : <span />}<Button onClick={() => setConnectionOpen(false)}>Done</Button></DialogActions>
    </Box></Dialog>

  </Stack>;
}
