import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import AddOutlined from "@mui/icons-material/AddOutlined";
import ChatBubbleOutline from "@mui/icons-material/ChatBubbleOutline";
import AccountTreeOutlined from "@mui/icons-material/AccountTreeOutlined";
import ArrowUpwardOutlined from "@mui/icons-material/ArrowUpwardOutlined";
import BarChartOutlined from "@mui/icons-material/BarChartOutlined";
import TableChartOutlined from "@mui/icons-material/TableChartOutlined";
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Divider, IconButton,
  LinearProgress, List, ListItemButton, ListItemIcon, ListItemText, Menu, MenuItem, Paper, Stack,
  TextField, Typography,
} from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ScopePicker } from "../../components/discovery/ScopePicker";
import {
  errorMessage, loadCatalog, loadWorkspace, saveWorkspace, newCard, starter, tableInput, toolLabels,
  type Card, type Catalog, type Dashboard, type Preferences, type Tool, type ToolKind,
} from "./dashboard";
import {
  askDashboard, loadAnswer, loadAnswerTables, prepareAnswer, type AnswerReview, type Exchange, type Question,
} from "./answers";
import { AnswerPanels } from "./AnswerPanels";
import { ToolCard } from "./ToolCard";
import { ExampleDashboard } from "./ExampleDashboard";

const Flowchart = lazy(() => import("./Flowchart").then(module => ({ default: module.Flowchart })));

function newDashboard(collection = ""): Dashboard {
  return { id: crypto.randomUUID(), name: "Untitled dashboard", collection, table: "", turns: [], cards: [], answers: [] };
}

function restore(storage: string, persisted: Preferences | null, collection: string, opened?: Exchange, example = false): Preferences {
  try {
    const saved = persisted ?? JSON.parse(localStorage.getItem(storage) ?? "null") as Preferences | null;
    const active = saved?.dashboards.find(item => item.id === saved.active);
    if (saved && active) {
      if (opened) {
        const match = saved.dashboards.find(item => item.answers?.some(answer => answer.id === opened.id));
        if (match) return { ...saved, active: match.id };
        const created = newDashboard(collection);
        created.name = opened.question.question.slice(0, 48);
        created.answers = [opened];
        return { active: created.id, dashboards: [created, ...saved.dashboards] };
      }
      if (!collection) return saved;
      const scopeOf = (item: Dashboard) => item.collection ?? item.cards[item.cards.length - 1]?.collection;
      if (scopeOf(active) === collection) return saved;
      const match = saved.dashboards.find(item => scopeOf(item) === collection);
      if (match) return { ...saved, active: match.id };
      const created = newDashboard(collection);
      return { active: created.id, dashboards: [created, ...saved.dashboards] };
    }
  } catch { /* Browser storage may be unavailable. */ }
  const first = newDashboard(collection);
  if (example && !opened) {
    first.name = "Cloud computing example";
    first.exampleLayout = {category: "", tableFirst: false};
  }
  if (opened) {
    first.name = opened.question.question.slice(0, 48);
    first.answers = [opened];
  }
  return { dashboards: [first], active: first.id };
}

type Request = { question: Question; redoOf?: Exchange["redoOf"]; replace?: string; fromChat?: boolean };

function Workspace({ catalog, persisted, initialCollection, opened }: {
  catalog: Catalog; persisted: Preferences | null; initialCollection: string; opened?: Exchange;
}) {
  const storage = `osii:dashboard-builder:v1:${catalog.library}`;
  const [workspace, setWorkspace] = useState(() => restore(storage, persisted, initialCollection, opened, Boolean(catalog.example)));
  const writes = useRef(Promise.resolve());
  const [storageError, setStorageError] = useState(false);
  const [message, setMessage] = useState("");
  const [modelAlias, setModelAlias] = useState("");
  const [pending, setPending] = useState<{ request: Request; review: AnswerReview }>();
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const [showAdvanced, setShowAdvanced] = useState(() =>
    workspace.dashboards.some(item => item.id === workspace.active && item.cards.length > 0));
  const [showFlow, setShowFlow] = useState(false);
  const conversation = useRef<HTMLDivElement>(null);
  const dashboard = workspace.dashboards.find(item => item.id === workspace.active)!;
  const exchanges = dashboard.answers ?? [];
  const selectedModel = catalog.models.find(item => item.alias === (modelAlias || catalog.default));
  const collection = dashboard.collection ?? (dashboard.cards[dashboard.cards.length - 1]?.collection || initialCollection);
  const table = dashboard.table ?? "";
  const tables = useQuery({
    queryKey: ["dashboard-answer-tables", collection], enabled: Boolean(collection),
    queryFn: ({ signal }) => loadAnswerTables(collection, signal),
  });
  const canAsk = Boolean(collection && selectedModel && !sending && !pending);
  const latestExchange = exchanges.find(item => !item.redoOf);

  useEffect(() => {
    writes.current = writes.current.then(() => saveWorkspace(workspace))
      .then(() => { setStorageError(false); })
      .catch(() => { setStorageError(true); });
  }, [workspace]);

  useEffect(() => {
    const chat = conversation.current;
    if (chat) chat.scrollTop = chat.scrollHeight;
  }, [dashboard.id, latestExchange?.id, latestExchange?.response, sending]);

  function update(id: string, edit: (item: Dashboard) => Dashboard) {
    setWorkspace(current => ({
      ...current, dashboards: current.dashboards.map(item => item.id === id ? edit(item) : item),
    }));
  }

  function changeAnswers(edit: (items: Exchange[]) => Exchange[]) {
    update(dashboard.id, old => ({ ...old, answers: edit(old.answers ?? []) }));
  }

  function updateCard(card: Card) {
    update(dashboard.id, old => ({ ...old, cards: old.cards.map(item => item.id === card.id ? card : item) }));
  }

  function addTools(tools: Tool[], selectedCollection = collection, source = "") {
    const cards = tools.map(tool => ({ ...newCard(tool, selectedCollection, selectedModel?.alias), source }));
    if (cards[0]?.tool.kind === "filter" && cards[1]?.tool.kind === "summarize") cards[1].sourceCard = cards[0].id;
    update(dashboard.id, old => ({ ...old, cards: [...old.cards, ...cards] }));
    setMenu(null);
    setShowAdvanced(true);
  }

  function switchChat(id: string) {
    setWorkspace(current => ({ ...current, active: id }));
    setMessage("");
    setError("");
    setConnectionError("");
    setShowAdvanced(workspace.dashboards.some(item => item.id === id && item.cards.length > 0));
    setShowFlow(false);
  }

  function addDashboard() {
    const created = newDashboard(collection || initialCollection);
    setWorkspace(current => ({ ...current, dashboards: [created, ...current.dashboards] }));
    switchChat(created.id);
  }

  function connect(sourceId: string, targetId: string) {
    const index = dashboard.cards.findIndex(item => item.id === targetId);
    const target = dashboard.cards[index];
    const prior = dashboard.cards.slice(0, index).find(item => item.id === sourceId);
    if (!target || target.tool.kind === "extract" || target.attempt || !prior
        || prior.tool.kind === "summarize" || prior.collection !== target.collection) {
      setConnectionError("Connect a table-producing tool to a later draft tool in the same collection.");
      return;
    }
    setConnectionError("");
    updateCard({ ...target, source: "", sourceCard: prior.id });
  }

  async function submit(request: Request, review: AnswerReview, confirmed: boolean) {
    const result = await askDashboard(request.question, review, confirmed);
    const text = request.question.question;
    const name = text.length > 48 ? `${text.slice(0, 47).trimEnd()}…` : text;
    update(dashboard.id, old => ({
      ...old, name: old.name === "Untitled dashboard" ? name : old.name,
      answers: [{ id: result.run_id, question: request.question, hidden: [], kept: [], redoOf: request.redoOf },
        ...(old.answers ?? []).filter(item => item.id !== request.replace)],
    }));
    if (request.fromChat) setMessage("");
    setShowAdvanced(false);
  }

  async function start(request: Request, accepted?: AnswerReview) {
    if (sending) return;
    setSending(true);
    setError("");
    setPending(undefined);
    try {
      const review = accepted ?? await prepareAnswer(request.question);
      if (review.connection.remote && !accepted) setPending({ request, review });
      else await submit(request, review, Boolean(accepted));
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setSending(false);
    }
  }

  function ask(text: string) {
    if (!canAsk || !selectedModel || !text.trim()) return;
    const selectedTable = table && table !== "documents" ? table : null;
    const documentsOnly = table === "documents";
    const previous = exchanges.filter(item => !item.redoOf && item.response
      && item.question.collection_id === collection && item.question.table === selectedTable
      && Boolean(item.question.documents_only) === documentsOnly)
      .slice(0, 2).reverse().map(item => item.question.question);
    void start({ question: { collection_id: collection, model: selectedModel.alias, question: text.trim(),
      table: selectedTable, documents_only: documentsOnly, previous }, fromChat: true });
  }

  function complete(item: Exchange, response: string, panels: string[]) {
    changeAnswers(items => items.map(old => {
      if (old.id === item.id) return { ...old, response };
      const redo = item.redoOf;
      const id = redo?.panel ?? redo?.view;
      if (!redo || !id || redo.id !== old.id || old.kept.includes(id)) return old;
      const replacement = panels.includes(id) || (!redo.panel && redo.view === "line" && panels.includes("bar"));
      return replacement ? { ...old, hidden: [...new Set([...old.hidden, id])] } : old;
    }));
  }

  return <Box sx={{ maxWidth: 1680, mx: "auto" }}>
    <Stack direction={{ xs: "column", sm: "row" }} justifyContent="space-between" alignItems={{ sm: "center" }}
      spacing={1} sx={{ mb: 2 }}>
      <Typography component="h1" variant="h4" sx={{ fontWeight: 750, letterSpacing: "-0.026em" }}>Build a Dashboard</Typography>
      <Button size="small" variant="text" aria-expanded={showAdvanced}
        onClick={() => setShowAdvanced(!showAdvanced)}>{showAdvanced ? "Hide advanced tools" : "Advanced tools"}</Button>
    </Stack>
    {storageError && <Alert severity="warning" sx={{ mb: 2 }}>Dashboard changes could not be saved to this library.</Alert>}
    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "256px minmax(0, 1fr)" },
      gap: { xs: 1.5, md: 2 }, alignItems: "start" }}>
      <Paper component="aside" aria-label="Dashboard chats" variant="outlined" sx={{
        minWidth: 0, overflow: "hidden", position: { md: "sticky" }, top: { md: 94 },
      }}>
        <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ px: 1.5, py: 1 }}>
          <Typography component="h2" variant="subtitle2" sx={{ fontWeight: 750 }}>Chats</Typography>
          <IconButton aria-label="New dashboard chat" size="small" disabled={sending || Boolean(pending)} onClick={addDashboard}>
            <AddOutlined fontSize="small" />
          </IconButton>
        </Stack>
        <List dense disablePadding aria-label="Chats" sx={{ px: 0.75, pb: 1, maxHeight: 150, overflowY: "auto" }}>
          {workspace.dashboards.map(item => <ListItemButton key={item.id} selected={item.id === dashboard.id}
            disabled={sending || Boolean(pending)} onClick={() => switchChat(item.id)} sx={{ borderRadius: 1, px: 0.75, py: 0.25 }}>
            <ListItemIcon sx={{ minWidth: 25 }}><ChatBubbleOutline sx={{ fontSize: 15 }} /></ListItemIcon>
            <ListItemText primary={item.name} slotProps={{ primary: { noWrap: true, title: item.name } }} />
          </ListItemButton>)}
        </List>
        <Divider />
        <Stack ref={conversation} role="log" aria-label="Conversation" aria-live="polite" spacing={1}
          sx={{ p: 1.25, minHeight: 80, maxHeight: { xs: 180, md: "35vh" }, overflowY: "auto" }}>
          {exchanges.filter(item => !item.redoOf).length === 0 &&
            <Typography variant="body2" color="text.secondary">Ask what you want to see or understand.</Typography>}
          {[...exchanges].reverse().filter(item => !item.redoOf).map(item => <Stack key={item.id} spacing={0.65}>
            <Typography variant="body2" sx={{ alignSelf: "flex-end", bgcolor: "action.selected",
              px: 1, py: 0.65, borderRadius: 1, overflowWrap: "anywhere", maxWidth: "100%" }}>
              {item.question.question}
            </Typography>
            {item.response && <Typography variant="body2" sx={{ bgcolor: "action.hover", px: 1, py: 0.65,
              borderRadius: 1, overflowWrap: "anywhere" }}>{item.response}</Typography>}
          </Stack>)}
          {sending && <Typography variant="body2" role="status">Preparing the question…</Typography>}
        </Stack>
        <Stack component="form" spacing={0.8} onSubmit={(event: FormEvent) => { event.preventDefault(); ask(message); }}
          sx={{ px: 1.25, pb: 1.25 }}>
          {error && <Alert severity="error">{error}</Alert>}
          <Stack direction="row" spacing={0.5} alignItems="end">
            <TextField fullWidth size="small" multiline maxRows={4} label="Ask a question" placeholder="Plot the reported values"
              value={message} disabled={sending} onChange={event => setMessage(event.target.value)}
              slotProps={{ htmlInput: { maxLength: 2000 } }}
              onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault(); event.currentTarget.closest("form")?.requestSubmit();
              } }} />
            <IconButton type="submit" color="primary" size="small" aria-label="Send question"
              sx={{ mb: 0.45 }} disabled={!canAsk || !message.trim()}><ArrowUpwardOutlined /></IconButton>
          </Stack>
          <TextField select size="small" label="Chat model" value={selectedModel?.alias ?? ""} disabled={sending || !catalog.models.length}
            onChange={event => setModelAlias(event.target.value)}>
            <MenuItem value="">{catalog.models.length ? "Choose a model" : "Configure a chat model in Setup"}</MenuItem>
            {catalog.models.map(model => <MenuItem key={model.alias} value={model.alias}>{model.model} · {model.alias}</MenuItem>)}
          </TextField>
        </Stack>
      </Paper>
      <Stack component="section" spacing={2} aria-label="Dashboard results" sx={{ minWidth: 0 }}>
        <Paper variant="outlined" sx={{ p: 1.25 }}>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
            <Box sx={{ flex: 1 }}><ScopePicker value={{ scope_type: "collection", collection_id: collection }}
              allowedTypes={["collection"]} disabled={sending || Boolean(pending)} onChange={scope =>
                update(dashboard.id, old => ({ ...old, collection: scope.scope_type === "collection" ? scope.collection_id : "", table: "" }))} /></Box>
            {Boolean(tables.data?.length || table) && <TextField fullWidth select size="small" label="Data source" value={table}
              disabled={sending || Boolean(pending)} sx={{ flex: 1 }}
              onChange={event => update(dashboard.id, old => ({ ...old, table: event.target.value }))}>
              <MenuItem value="">Automatic</MenuItem>
              <MenuItem value="documents">Collection documents</MenuItem>
              {table && table !== "documents" && !tables.data?.some(item => item.filename === table) && <MenuItem value={table}>Previously selected table</MenuItem>}
              {tables.data?.map(item => <MenuItem key={item.filename} value={item.filename}>{item.title}</MenuItem>)}
            </TextField>}
          </Stack>
        </Paper>
        {catalog.example && dashboard.exampleLayout && collection === catalog.example.collection &&
          <ExampleDashboard document={catalog.example.document} layout={dashboard.exampleLayout}
            onChange={exampleLayout => update(dashboard.id, old => ({...old, exampleLayout}))} />}
        {!exchanges.length && !showAdvanced && !dashboard.exampleLayout && <Paper variant="outlined" sx={{ p: { xs: 2, sm: 3 }, bgcolor: "background.paper" }}>
          <Stack spacing={1.5} alignItems="flex-start">
            <Typography component="h2" variant="h5" fontWeight={750}>What would you like to see?</Typography>
            <Typography color="text.secondary" variant="body2">
              {collection ? "Ask a question or start with an example." : "Choose a collection to ask about."}
            </Typography>
            <Stack direction={{ xs: "column", sm: "row" }} gap={1} flexWrap="wrap">
              {[
                { label: "Plot reported values", prompt: "Plot comparable numerical values reported in this collection as a bar chart.", icon: <BarChartOutlined /> },
                { label: "Map the findings", prompt: "Make a diagram grouping the main lessons and findings from these reports.", icon: <AccountTreeOutlined /> },
                { label: "Compare in a table", prompt: "Compare the most important findings from these reports in a table.", icon: <TableChartOutlined /> },
              ].map(item => <Button key={item.label} disabled={!canAsk} variant="outlined" size="small"
                startIcon={item.icon} onClick={() => ask(item.prompt)}>{item.label}</Button>)}
            </Stack>
          </Stack>
        </Paper>}
        {exchanges.map(exchange => <AnswerPanels key={exchange.id} exchange={exchange} onComplete={complete}
          onKeep={(id, view) => changeAnswers(items => items.map(item => item.id !== id ? item : {
            ...item, kept: item.kept.includes(view) ? item.kept.filter(kept => kept !== view) : [...item.kept, view],
          }))}
          onHide={(id, view) => changeAnswers(items => items.map(item => item.id !== id ? item : {
            ...item, hidden: [...new Set([...item.hidden, view])],
          }))}
          onRedo={(item, view, panel) => void start({ question: { ...item.question, model: selectedModel?.alias ?? item.question.model,
            focus: view ?? item.question.focus, panel: panel ?? item.question.panel }, redoOf: view ? { id: item.id, view, panel } : item.redoOf,
            replace: view ? undefined : item.id })}
          onCancel={id => changeAnswers(items => items.filter(item => item.id !== id))} />)}
        {showAdvanced && <Stack component="section" spacing={1.4} aria-label="Advanced tools">
          <Stack direction="row" justifyContent="space-between" alignItems="center" gap={1}>
            <Typography component="h2" variant="h6" fontWeight={700}>Advanced tools</Typography>
            <Stack direction="row" spacing={1}>
              <Button size="small" disabled={!dashboard.cards.length} onClick={() => setShowFlow(!showFlow)}>Workflow</Button>
              <Button size="small" variant="outlined" startIcon={<AddOutlined />} onClick={event => setMenu(event.currentTarget)}>Add tool</Button>
            </Stack>
          </Stack>
          {showFlow && dashboard.cards.length > 0 && <Paper variant="outlined" sx={{ overflow: "hidden" }}>
            <Suspense fallback={<LinearProgress aria-label="Loading workflow" />}>
              <Flowchart cards={dashboard.cards} onConnect={connect} />
            </Suspense>
            {connectionError && <Alert severity="warning">{connectionError}</Alert>}
          </Paper>}
          {dashboard.cards.map((card, index) => {
            const input = tableInput(card, dashboard.cards.slice(0, index));
            return <ToolCard key={card.id} card={card} catalog={catalog} source={input.filename}
              waitingFor={input.waitingFor} onChange={updateCard}
              onRemove={() => update(dashboard.id, old => ({ ...old, cards: old.cards.filter(item => item.id !== card.id) }))}
              onFollowUp={(kind, source) => addTools([starter(kind)], card.kept?.collection_id ?? card.collection, source)} />;
          })}
        </Stack>}
      </Stack>
    </Box>
    <Menu anchorEl={menu} open={Boolean(menu)} onClose={() => setMenu(null)}>
      {(Object.keys(toolLabels) as ToolKind[]).map(kind =>
        <MenuItem key={kind} onClick={() => addTools([starter(kind)])}>{toolLabels[kind]}</MenuItem>)}
      <Divider />
      <MenuItem onClick={() => addTools([starter("filter"), starter("summarize")])}>Find and summarize</MenuItem>
    </Menu>
    <Dialog open={Boolean(pending)} onClose={() => setPending(undefined)} maxWidth="sm" fullWidth>
      <DialogTitle>Send to a remote model?</DialogTitle>
      {pending && <DialogContent>
        <Stack spacing={1}>
          <Typography variant="body2">
            Your question and {pending.request.question.previous.length ? "previous questions, plus " : ""}
            {pending.review.table ? "the table schema and up to three sample rows" : "the selected excerpts below"} will be sent
            to {pending.review.connection.model} at {pending.review.connection.destination}.
          </Typography>
          {pending.review.call_budget > 1 && <Typography variant="body2">
            The extraction may use up to {pending.review.call_budget} model calls.
          </Typography>}
          {pending.review.sources.map((source, index) => <Box component="details" key={index}>
            <summary>{source.filename}</summary>
            <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>{source.excerpt}</Typography>
          </Box>)}
          {pending.review.table && <Box component="details">
            <summary>Preview shared data</summary>
            <Typography variant="body2">{pending.review.table.fields.map(field => field.label).join(", ")}</Typography>
            {pending.review.table.sample_rows.map((row, index) => <Typography key={index} variant="body2" sx={{ mt: 0.5 }}>
              {Object.entries(row).map(([key, value]) => `${key}: ${value ?? "—"}`).join(" · ")}
            </Typography>)}
          </Box>}
        </Stack>
      </DialogContent>}
      <DialogActions>
        <Button onClick={() => setPending(undefined)}>Cancel</Button>
        <Button variant="contained" onClick={() => pending && void start(pending.request, pending.review)}>Send and build</Button>
      </DialogActions>
    </Dialog>
  </Box>;
}

export function DashboardBuilderPage() {
  const [params] = useSearchParams();
  const run = params.get("run_id");
  const catalog = useQuery({ queryKey: ["dashboard-builder-models"], queryFn: loadCatalog, retry: false });
  const workspace = useQuery({ queryKey: ["dashboard-builder-workspace"], queryFn: loadWorkspace, retry: false,
    staleTime: 0, refetchOnWindowFocus: false });
  const direct = useQuery({ queryKey: ["dashboard-answer", run], enabled: Boolean(run && /^[a-f0-9]{32}$/.test(run)),
    queryFn: ({ signal }) => loadAnswer(run!, signal), retry: false });
  if (catalog.isPending || workspace.isPending) return <LinearProgress aria-label="Loading Dashboard Builder" />;
  if (catalog.isError) return <Stack spacing={2}>
    <Typography component="h1" variant="h4">Build a Dashboard</Typography>
    <Alert severity="warning" action={<Button onClick={() => void catalog.refetch()}>Retry</Button>}>
      Dashboard Builder is available in the local sidecar library profile.
    </Alert>
  </Stack>;
  if (workspace.isError) return <Alert severity="error" action={<Button onClick={() => void workspace.refetch()}>Retry</Button>}>
    Could not open the saved dashboards.
  </Alert>;
  if (run && direct.isLoading) return <LinearProgress aria-label="Loading dashboard result" />;
  if (run && !direct.data?.question) return <Alert severity="warning">This dashboard result is unavailable in the current library.</Alert>;
  const question = direct.data?.question;
  const opened = run && question ? { id: run, question, hidden: [], kept: [] } : undefined;
  const collection = question?.collection_id ?? params.get("collection_id") ?? catalog.data.example?.collection ?? "";
  return <Workspace key={`${catalog.data.library}:${collection}:${run ?? ""}`}
    catalog={catalog.data} persisted={workspace.data ?? null} initialCollection={collection} opened={opened} />;
}
