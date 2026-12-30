import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress,
  MenuItem, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography,
} from "@mui/material";
import SearchOutlined from "@mui/icons-material/SearchOutlined";
import ChatOutlined from "@mui/icons-material/ChatOutlined";
import { useMutation, useQuery } from "@tanstack/react-query";
import { apiJson } from "../../../api/client";
import { listModelProviders } from "../../../api/queue";
import { EndpointFields } from "../../models/components/EndpointFields";
import { ModelPicker, type ModelOption } from "../../models/components/ModelPicker";
import { suggestedConnectionName } from "../../models/connectionName";

export type ModelRole = "embedding" | "language";
type Verification = {
  state: "ready" | "failed" | "needs_connection" | "needs_test"; models: string[]; bundled: boolean;
  detail?: string | null; override?: { default: string | null; model: string | null };
};
export type QuickStart = { ready: boolean; flow_id: string } & Record<ModelRole, Verification>;
const labels = { embedding: "AI-powered search", language: "Chat & writing" };
const presets = [
  { id: "openrouter", label: "OpenRouter", url: "https://openrouter.ai/api/v1" },
  { id: "ollama", label: "Ollama", url: "http://127.0.0.1:11434" },
  { id: "custom", label: "Other OpenAI-compatible provider", url: "" },
];
const statusLabels = { ready: "Ready", failed: "Test failed", needs_test: "Test needed", needs_connection: "Not connected" };

export function getQuickStart() {
  return apiJson<QuickStart>("/api/intake/quick-start");
}

function ConnectModel({ role: initialRole, onClose, onSaved }: { role: ModelRole; onClose: () => void; onSaved: (value: QuickStart) => void }) {
  const providers = useQuery({ queryKey: ["admin", "model-providers"], queryFn: listModelProviders });
  const [role, setRole] = useState(initialRole);
  const [connection, setConnection] = useState("");
  const providerId = connection.startsWith("saved:") ? connection.slice(6) : "";
  const [endpoint, setEndpoint] = useState("");
  const [key, setKey] = useState("");
  const [model, setModel] = useState("");
  const provider = providers.data?.providers.find(item => item.id === providerId);
  const address = (provider?.base_url ?? endpoint).trim().replace(/\/$/, "");
  const type = provider?.type ?? (connection === "ollama" ? "ollama" : "openai");
  const capability = role === "language" ? "chat" : "embedding";
  const discovery = useMutation({
    mutationFn: () => apiJson<{ models: ModelOption[] }>("/api/admin/model-providers/discover", {
      method: "POST", json: { provider_id: providerId || undefined, base_url: address, type, api_key: provider ? undefined : key },
    }),
    onSuccess: ({ models }) => {
      const matching = models.filter(item => !item.capabilities.length || item.capabilities.includes(capability));
      setModel(matching.length === 1 ? matching[0].id : "");
    },
  });
  const connect = useMutation({
    mutationFn: () => apiJson<QuickStart>("/api/intake/quick-start/connect", {
      method: "POST",
      json: { role, model, provider_id: providerId, protocol: type, endpoint: address, key: provider ? "" : key,
        display_name: suggestedConnectionName(address) },
    }),
    onSuccess: onSaved,
  });
  const reset = () => { setModel(""); discovery.reset(); connect.reset(); };
  const models = (discovery.data?.models ?? []).filter(item => !item.capabilities.length || item.capabilities.includes(capability));
  const busy = discovery.isPending || connect.isPending;
  const error = connect.error ?? discovery.error ?? providers.error;
  const saved = providers.data?.providers.filter(item => !item.implicit) ?? [];

  return (
    <Dialog open onClose={busy ? undefined : onClose} fullWidth maxWidth="sm"
      sx={{ "& .MuiButton-root, & .MuiToggleButton-root": { textTransform: "none" } }}>
      <DialogTitle>Connect a model</DialogTitle>
      <DialogContent>
        <Stack component="fieldset" disabled={busy} spacing={1.5} sx={{ border: 0, m: 0, px: 0, pt: 1, minWidth: 0 }}>
          <ToggleButtonGroup size="small" color="secondary" exclusive fullWidth value={role}
            disabled={busy} aria-label="Use this model for" onChange={(_, next) => {
              if (next) { setRole(next); reset(); }
            }}>
            <ToggleButton value="language">{labels.language}</ToggleButton>
            <ToggleButton value="embedding">{labels.embedding}</ToggleButton>
          </ToggleButtonGroup>
          <TextField select size="small" label="Connection" value={connection} disabled={busy}
            onChange={event => {
              const choice = event.target.value;
              setConnection(choice);
              setEndpoint(presets.find(item => item.id === choice)?.url ?? "");
              setKey("");
              reset();
            }}>
            {saved.map(item => (
              <MenuItem key={item.id} value={"saved:" + item.id}>{item.display_name || item.id} · {item.base_url}</MenuItem>
            ))}
            {presets.map(item => <MenuItem key={item.id} value={item.id}>{item.label}</MenuItem>)}
          </TextField>
          {connection === "openrouter" && <TextField size="small" type="password" autoComplete="new-password"
            label="API key" value={key} onChange={event => { setKey(event.target.value); reset(); }} />}
          {(connection === "ollama" || connection === "custom") &&
            <EndpointFields baseUrl={endpoint} onBaseUrl={value => { setEndpoint(value); reset(); }}
              apiKey={key} onApiKey={value => { setKey(value); reset(); }} showCredential={type === "openai"}
              urlHelp={type === "ollama" ? "Enter the address of a running Ollama server." : "Enter the API base address, including /v1 where required."} />}
          {discovery.isSuccess && (models.length ? (
            <ModelPicker label="Model" value={model} options={models} onChange={value => { setModel(value); connect.reset(); }}
              disabled={busy} helperText={models.length === 1 ? "One model available" : "Type to filter models"} />
          ) : <Alert severity="info">No matching models were listed. Try another connection.</Alert>)}
          {error && <Alert severity="error">{error.message}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button color="secondary" disabled={busy} onClick={onClose}>Cancel</Button>
        {models.length ? (
          <Button variant="contained" color="secondary" disabled={busy || !model} onClick={() => connect.mutate()}>
            {connect.isPending ? "Testing…" : "Save and test"}
          </Button>
        ) : (
          <Button variant="contained" color="secondary" onClick={() => discovery.mutate()}
            disabled={busy || !address || (connection === "openrouter" && !key.trim())}>
            {discovery.isPending ? "Finding models…" : "Find models"}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}

export function QuickStartModels({ data, loading, error, onUpdate, onRefresh, servicesPath = "/services" }: {
  servicesPath?: string;
  data?: QuickStart; loading: boolean; error?: Error | null;
  onUpdate: (value: QuickStart) => void; onRefresh: () => void;
}) {
  const [showSaved, setShowSaved] = useState(false);
  const firstConnection = data && !data.ready && !data.embedding.bundled &&
    !data.language.override && !data.embedding.override &&
    data.embedding.state !== "failed" && data.language.state !== "failed";
  const [connecting, setConnecting] = useState<ModelRole | null>(null);
  const test = useMutation({
    mutationFn: (role: ModelRole) => apiJson<QuickStart>(`/api/intake/quick-start/check/${role}`, { method: "POST" }),
    onSuccess: onUpdate,
  });
  return (
    <section aria-label="Model connections">
      <Stack spacing={1}>
        {loading && <LinearProgress aria-label="Checking saved models" />}
        {error && <Alert severity="error" action={<Button onClick={onRefresh}>Retry</Button>}>{error.message}</Alert>}
        {test.error && <Alert severity="error">{test.error.message}</Alert>}
        {firstConnection && <Stack direction="row" flexWrap="wrap" alignItems="center" gap={1}>
          <Button color="secondary" variant="contained" disabled={test.isPending}
            onClick={() => setConnecting("language")}>Connect a model</Button>
          {(data.language.models.length > 0 || data.embedding.models.length > 0) &&
            <Button size="small" color="secondary" aria-expanded={showSaved} onClick={() => setShowSaved(!showSaved)}>
              {showSaved ? "Hide saved models" : "Show saved models"}
            </Button>}
        </Stack>}
        {data && (!firstConnection || showSaved) && <Box sx={{ border: 1, borderColor: "divider", borderRadius: 2, overflow: "hidden" }}>
          {(["language", "embedding"] as const).map(role => {
            const item = data[role];
            const ready = item.state === "ready";
            const needsTest = !ready && item.state !== "needs_connection";
            const Icon = role === "language" ? ChatOutlined : SearchOutlined;
            const optional = data.ready && !ready && item.state !== "failed";
            return <Box key={role} sx={{ px: 1.5, py: 1, "& + &": { borderTop: 1, borderColor: "divider" } }}>
              <Box sx={{ display: "grid", alignItems: "center", columnGap: 1.25, rowGap: .5,
                gridTemplateColumns: { xs: "20px minmax(0,1fr) auto", sm: "20px 152px minmax(0,1fr) auto 148px" },
                gridTemplateAreas: { xs: '"icon role status" ". model model" ". buttons buttons"', sm: '"icon role model status buttons"' } }}>
                <Icon color="secondary" fontSize="small" sx={{ gridArea: "icon" }} />
                <Typography variant="body2" fontWeight={700} sx={{ gridArea: "role" }}>
                  {labels[role]}
                </Typography>
                {item.override ? <Box sx={{ gridArea: "model", overflowWrap: "anywhere" }}>
                  <Typography variant="body2">Default · {item.override.default ?? "None"}</Typography>
                  <Typography component={Link} to={servicesPath} color="secondary" variant="caption">
                    {role === "language" ? "Writing" : "Search"} override · {item.override.model ?? "Check Services"}
                  </Typography>
                </Box> : item.models.length > 0 && <Typography variant="body2" color="text.secondary" sx={{ gridArea: "model", overflowWrap: "anywhere" }}>
                  {item.models.join(" · ")}
                </Typography>}
                <Chip size="small" sx={{ gridArea: "status" }} label={optional ? "Optional" : statusLabels[item.state]}
                  color={ready ? "success" : item.state === "failed" ? "warning" : "default"} />
                <Stack direction="row" justifyContent="end" gap={.5} sx={{ gridArea: "buttons" }}>
                  {needsTest && <Button color="secondary" variant={optional ? "outlined" : "contained"} size="small" disabled={test.isPending}
                    aria-label={`Test saved model for ${labels[role]}`} onClick={() => test.mutate(role)}>
                    {test.isPending && test.variables === role ? "Testing…" : "Test"}
                  </Button>}
                  {!item.bundled && <Button color="secondary" variant={data.ready || needsTest || role === "embedding" ? "text" : "contained"} size="small"
                    aria-label={`${ready ? "Change" : "Connect"} model for ${labels[role]}`}
                    disabled={test.isPending} onClick={() => setConnecting(role)}>
                    {ready ? "Change" : "Connect"}
                  </Button>}
                </Stack>
              </Box>
              {item.state === "failed" && item.detail && <Alert severity="warning" sx={{ mt: 1 }}>{item.detail}</Alert>}
            </Box>;
          })}
        </Box>}
      </Stack>
      {connecting && <ConnectModel role={connecting} onClose={() => setConnecting(null)}
        onSaved={value => { setConnecting(null); onUpdate(value); }} />}
    </section>
  );
}
