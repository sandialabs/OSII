import { ToolTitle } from "../../components/workbench/ToolWorkspace";
import { useEffect, useRef, useState } from "react";
import {
  Alert, Box, Button, Checkbox, FormControlLabel, IconButton, LinearProgress, MenuItem, Paper,
  Stack, Tab, Tabs, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from "@mui/material";
import HelpOutline from "@mui/icons-material/HelpOutline";
import BarChartOutlined from "@mui/icons-material/BarChartOutlined";
import SendRounded from "@mui/icons-material/SendRounded";
import { ConfirmRemoval } from "../../components/discovery/HistoryControls";
import { archivedAnswer, clearArchivedQuestions, removeBrowserItem, saveBrowserItem, type BrowserItem } from "../../components/discovery/browserHistory";
import StopCircleOutlined from "@mui/icons-material/StopCircleOutlined";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { libraryKey } from "../../api/librarySession";
import { ToolHistory, type RecentItem } from "../../components/discovery/ToolHistory";
import { SourcePicker } from "../../components/discovery/SourcePicker";
import { askParams, fromSearch, keyOf, questionSource, type Source, type SourceKey } from "../../components/discovery/sources";
import { useWorkbenchHome } from "../../hooks/useWorkbenchHome";
import { ask, models, preview, type AnswerMode, type Model, type Scope, type Turn } from "./api";
import { Results } from "./Results";
import { Issue, Pending } from "./RunStatus";
import { Analysis, Proposal } from "./Analysis";

type SavedTurn = Turn & { updated?: string; id?: string };
type TurnLocation = { fingerprint: string; index: number; archived?: string };

function readHistory(key: string): SavedTurn[] {
  try {
    const value = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(value) ? value : [];
  } catch { return []; }
}

// Keep the live conversation short. Earlier answers stay in this browser
// and are never sent as context when the user opens them from History.
function recentQuestions(archive: BrowserItem[], open: (scope: Scope, turn: TurnLocation) => void,
  removed: (key: string, id: string) => void): RecentItem[] {
  const rows: RecentItem[] = archive.flatMap(row => {
    const { source, fingerprint, conversation } = row;
    if (!source || !fingerprint || !conversation) return [];
    return [{
      ...row, select: () => open(questionSource(source), { fingerprint, index: 0, archived: row.id }),
      remove: async () => { await removeBrowserItem("ask", row.id); removed(conversation, row.id); },
    }];
  });
  try {
    for (const key of Object.keys(localStorage)) {
      const parts = /^document-qa:v1:(\{.*\}):([^:]+)/.exec(key);
      if (!parts || key !== libraryKey(parts[0])) continue;
      const scope: Scope = JSON.parse(parts[1]);
      const source = fromSearch(askParams(scope));
      if (!source) continue;
      const fingerprint = parts[2];
      readHistory(key).forEach((turn, index) => {
        if (!turn.question || !turn.panels || turn.panels.some(panel => panel.run_id)) return;
        const id = turn.id ?? key + ":" + index;
        rows.push({
          id, title: turn.question, source, detail: turn.model,
          updated: turn.updated ?? "", select: () => open(scope, { fingerprint, index }),
          remove: () => {
            const live = readHistory(key);
            const position = turn.id ? live.findIndex(t => t.id === id) : index;
            if (position < 0 || JSON.stringify(live[position]) !== JSON.stringify(turn))
              throw new Error("This conversation changed. Reopen History.");
            live.splice(position, 1);
            if (live.length) localStorage.setItem(key, JSON.stringify(live));
            else localStorage.removeItem(key);
            removed(key, id);
          },
        });
      });
    }
  } catch { /* Storage is optional. Queued analyses are still available. */ }
  return rows;
}

function Conversation({ scope, model, restored, archived, back }: {
  scope: Scope; model?: Model; restored?: TurnLocation; archived?: SavedTurn; back: () => void;
}) {
  const fingerprint = restored?.fingerprint ?? model?.fingerprint ?? "";
  const storage = libraryKey("document-qa:v1:" + JSON.stringify(scope) + ":" + fingerprint);
  const [turns, setTurns] = useState(() => archived ? [archived] : readHistory(storage));
  const [text, setText] = useState("");
  const [mode, setMode] = useState<AnswerMode>("quick");
  const complete = mode === "comprehensive";
  const [confirmed, setConfirmed] = useState(false);
  const [selection, setSelection] = useState({
    turn: restored && turns[restored.index] ? restored.index : turns.length - 1, panel: 0, ref: "",
  });
  const [historyError, setHistoryError] = useState(false);
  useEffect(() => {
    const refresh = (event: Event) => {
      if (archived || (event as CustomEvent).detail !== storage) return;
      const next = readHistory(storage);
      setTurns(next);
      setSelection({ turn: next.length - 1, panel: 0, ref: "" });
    };
    window.addEventListener("osii:question-removed", refresh);
    return () => window.removeEventListener("osii:question-removed", refresh);
  }, [storage, archived]);
  const controller = useRef<AbortController | null>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const current = turns[selection.turn];
  const opening = useQuery({
    queryKey: ["document-qa", "preview", scope], queryFn: ({ signal }) => preview(scope, signal),
    enabled: !current, retry: false, networkMode: "always",
  });
  const coverage = opening.data?.find(panel => panel.total_files != null);
  const panels = current?.panels ?? opening.data ?? [];
  const active = panels[selection.panel];
  function save(next: SavedTurn[], index = next.length - 1) {
    setTurns(next);
    setSelection({ turn: index, panel: 0, ref: "" });
    try {
      if (next.length) localStorage.setItem(storage, JSON.stringify(next));
      else localStorage.removeItem(storage);
      setHistoryError(false);
    } catch { setHistoryError(true); }
  }
  const send = useMutation({
    mutationFn: (prompt: string) => {
      controller.current = new AbortController();
      return ask(prompt, scope, model!, confirmed, turns, controller.current.signal, mode);
    },
    onSuccess: async (response, question) => {
      const next = [...turns, { ...response, question, id: crypto.randomUUID(), updated: new Date().toISOString() }];
      try {
        while (next.length > 12) {
          const oldest = next[0];
          if (!oldest.panels.some(panel => panel.run_id)) {
            await saveBrowserItem("ask", {
              id: oldest.id ?? crypto.randomUUID(), updated: oldest.updated ?? "", title: oldest.question,
              source: fromSearch(askParams(scope)) ?? undefined, detail: oldest.model, conversation: storage, fingerprint,
            }, oldest);
          }
          next.shift();
        }
      } catch {
        // Preserve the older turn in the live conversation if archiving failed.
        save(next); setHistoryError(true); setText(""); return;
      }
      save(next); setText("");
    },
    retry: false, networkMode: "always",
  });
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    const pane = transcript.current;
    if (pane) pane.scrollTop = pane.scrollHeight;
  }, [turns, send.isPending, send.error]);
  useEffect(() => {
    if (restored) transcript.current?.children[restored.index]?.scrollIntoView({ block: "nearest" });
  }, [restored]);
  useEffect(() => {
    const pane = canvas.current;
    if (!pane) return;
    const evidence = selection.ref && pane.querySelector(`[data-evidence="${selection.ref}"]`);
    if (evidence) evidence.scrollIntoView({ block: "nearest" });
    else pane.scrollTop = 0;
  }, [selection]);
  const ready = Boolean(model && (complete || !model.remote || confirmed) && text.trim() && !send.isPending);
  const recommend = mode === "quick" && !scope.file && /\b(across|every|all (?:the )?(?:issues|documents|files)|throughout|over time|how many times)\b/i.test(text);
  const suggestions = scope.scan
    ? ["Chart storage by file type", "Show the 10 largest files", "Prepare the five newest PDFs for processing"]
    : complete && !scope.file ? ["Where do the accounts disagree?", "What changed over time?", "Which decisions were reversed and why?"]
    : scope.file ? ["Summarize this document", "What are the key findings?", "What dates are mentioned?"]
    : scope.selection ? ["Compare these documents", "What themes do they share?", "Where do they disagree?"]
    : ["Chart file counts by type", "How have the main themes changed over the decades?", "List the most recently modified files"];
  return <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", md: "minmax(280px, 31%) minmax(0, 1fr)" },
    gap: 1.25, height: { md: "max(420px, calc(100dvh - 235px))" } }}>
    <Paper variant="outlined" component="section" aria-label="Conversation" sx={{ display: "flex", flexDirection: "column", minHeight: 0, minWidth: 0 }}>
      <Stack direction="row" alignItems="center" gap={0.75} sx={{ px: 1.5, py: 0.75, borderBottom: 1, borderColor: "divider" }}>
        <Typography fontWeight={700} variant="subtitle2">Conversation</Typography>
        {archived ? <Button size="small" sx={{ ml: "auto" }} onClick={back}>Back to conversation</Button> : <>
          <Typography variant="caption" color="text.secondary" sx={{ ml: "auto" }}>This browser</Typography>
          <ConfirmRemoval label="Clear conversation" question="Clear this conversation?" action="Clear conversation"
            detail="Remove all questions and answers for this source and model in this browser. Queued analyses stay in the library."
            disabled={!turns.length || send.isPending} remove={async () => {
              await clearArchivedQuestions(storage);
              save([]);
            }} />
        </>}
      </Stack>
      <Stack ref={transcript} spacing={1.25} sx={{ overflowY: "auto", p: 1.5, flex: 1, maxHeight: { xs: "40vh", md: "none" } }}>
        {!turns.length && <Stack spacing={1}>
          <Typography variant="body2" fontWeight={600}>{scope.scan ? "Explore this scan" : scope.file ? "Ask about this file" : "Ask about these documents"}</Typography>
          {suggestions.map(prompt => <Button key={prompt} variant="outlined" color="secondary" size="small"
            sx={{ textAlign: "left", justifyContent: "start" }} onClick={() => setText(prompt)}>{prompt}</Button>)}
        </Stack>}
        {turns.map((message, index) => <Stack key={index} spacing={0.75}>
          <Typography variant="body2" sx={{ p: 1, bgcolor: "action.selected", borderRadius: 1, overflowWrap: "anywhere" }}>{message.question}</Typography>
          {!message.panels.some(p => p.run_id) && <Typography component="div" variant="body2" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
            {message.answer.split(/(\[S\d+\])/g).map((part, i) => {
              const ref = part.slice(1, -1);
              const panel = message.panels.findIndex(p => p.rows.some(row => row.ref === ref));
              return panel < 0 || !/^\[S\d+\]$/.test(part) ? part : <Button key={i} size="small" color="secondary"
                sx={{ minWidth: 0, p: 0, fontWeight: 700 }} onClick={() => setSelection({ turn: index, panel, ref })}>{part}</Button>;
            })}
          </Typography>}
          {message.warning && <Issue title="Results available without an answer" error={message.warning} warning context={message.model} />}
          <Stack direction="row" flexWrap="wrap" gap={0.5}>
            {message.panels.map((panel, i) => <Button key={i} color="secondary" size="small" sx={{ fontSize: 12, py: 0, textAlign: "left" }}
              variant={selection.turn === index && selection.panel === i ? "contained" : "outlined"}
              onClick={() => setSelection({ turn: index, panel: i, ref: "" })}>
              {panel.run_id ? "View analysis" : i + 1 + ". " + panel.step.title}
            </Button>)}
          </Stack>
        </Stack>)}
        {send.isPending && <Pending label={complete ? "Checking saved text" : "Asking " + model?.model} />}
        {send.isError && send.error.name === "AbortError" && <Typography variant="caption">Stopped waiting for the answer.</Typography>}
        {send.isError && send.error.name !== "AbortError" && <Issue title="Question failed" error={send.error} context={model?.model} />}
        {historyError && <Alert severity="warning">Could not save this conversation in the browser.</Alert>}
      </Stack>
      {!archived && <Stack sx={{ px: 1.25, pb: 1.25 }} spacing={0.5}>
        {!scope.scan && <>
          <ToggleButtonGroup exclusive fullWidth size="small" color="secondary" value={mode} disabled={send.isPending}
            aria-label="Answer mode" onChange={(_, value) => { if (value) setMode(value); }}
            sx={{ "& button": { fontSize: 12, lineHeight: 1.3, fontWeight: 650, textTransform: "none" } }}>
            <ToggleButton value="quick">Quick answer</ToggleButton>
            <ToggleButton value="comprehensive" sx={{ flexGrow: 1.4 }}>
              {scope.file ? "Examine entire file" : "Examine every file"}
            </ToggleButton>
            <ToggleButton value="chart" aria-label="Chart themes, roles or figures" sx={{ maxWidth: 38 }}>
              <Tooltip title="Chart themes, roles or figures"><BarChartOutlined fontSize="small" /></Tooltip>
            </ToggleButton>
          </ToggleButtonGroup>
          {recommend ? <Button size="small" color="secondary" disabled={send.isPending} onClick={() => setMode("comprehensive")}
            sx={{ textAlign: "left", justifyContent: "start", fontSize: 12 }}>For full coverage, examine every file →</Button>
            : <Typography variant="caption" color="text.secondary" lineHeight={1.4}>
            {complete ? "Comprehensive analysis · Review the workload before queuing."
              : mode === "chart" ? "Chart themes, people in a role or reported figures."
              : "Uses selected passages and file details."}
          </Typography>}
        </>}
        {!complete && model?.remote && <FormControlLabel sx={{ mx: 0 }} control={<Checkbox size="small" checked={confirmed}
          onChange={(_, checked) => setConfirmed(checked)} disabled={send.isPending} />}
          label={<Typography variant="caption">Send questions, recent chat and selected evidence to <b>{model.host}</b></Typography>} />}
        <TextField size="small" multiline minRows={2} maxRows={5} value={text} disabled={send.isPending}
          placeholder="Ask a question…" inputProps={{ maxLength: 2000, "aria-label": "Ask a question" }}
          onChange={e => setText(e.target.value)} onKeyDown={e => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && ready) { e.preventDefault(); send.mutate(text.trim()); }
          }} InputProps={{ endAdornment: send.isPending
            ? <IconButton size="small" aria-label="Stop waiting" onClick={() => controller.current?.abort()}><StopCircleOutlined /></IconButton>
            : complete ? undefined
            : <IconButton size="small" color="secondary" aria-label="Send question" disabled={!ready} onClick={() => send.mutate(text.trim())}><SendRounded /></IconButton> }} />
        {complete && !send.isPending && <Button size="small" color="secondary" variant="contained"
          disabled={!ready} onClick={() => send.mutate(text.trim())}>Preview analysis</Button>}
      </Stack>}
    </Paper>
    <Paper variant="outlined" component="section" aria-label="Evidence workspace" sx={{ minWidth: 0, display: "flex", flexDirection: "column", minHeight: 0 }}>
      <Stack direction="row" alignItems="center" sx={{ borderBottom: 1, borderColor: "divider", pr: 1 }}>
      <Tabs variant="scrollable" scrollButtons="auto" value={panels.length ? selection.panel : false}
        aria-label="Results" textColor="secondary" indicatorColor="secondary" onChange={(_, panel) => setSelection({ turn: selection.turn, panel, ref: "" })}
        sx={{ flex: 1, minWidth: 0, minHeight: 40, "& .Mui-selected": { color: "secondary.main" }, "& button": { minHeight: 40, textTransform: "none", py: 0.5 } }}>
        {panels.map((panel, i) => <Tab key={i} label={panel.step.title} />)}
      </Tabs>
      {!current && coverage?.total_files != null && <Typography variant="caption" color="text.secondary">
        {coverage.total_files.toLocaleString()} {coverage.total_files === 1 ? "file" : "files"}
        {scope.scan ? " · Metadata only" : coverage.metadata_only ? " · " + coverage.metadata_only.toLocaleString() + " metadata only" : ""}
      </Typography>}
      {current && <Button size="small" color="secondary" onClick={() => setSelection({ turn: -1, panel: 0, ref: "" })}>Overview</Button>}
      </Stack>
      <Box ref={canvas} sx={{ overflow: "auto", p: 1.75 }}>
        {!current && opening.isPending && <LinearProgress />}
        {!current && opening.isError && <Issue title="Could not load document preview" error={opening.error} check={() => void opening.refetch()} />}
        {active?.run_id ? <Analysis key={active.run_id} id={active.run_id} scope={scope} model={current?.model} />
          : current && active?.offer && model && !archived ? <Proposal key={selection.turn + active.offer.membership + current.question} question={current.question}
              scope={scope} offer={active.offer} model={model} confirmed={confirmed}
              queued={id => save(turns.map(t => t === current
                ? { ...t, updated: new Date().toISOString(), answer: "Analysis submitted. Open the results to check coverage and sources.",
                  panels: [{ ...active, run_id: id }] } : t), selection.turn)} />
          : active && <Results key={selection.turn + "-" + selection.panel + "-" + turns.length + "-" + current?.question}
              panel={active} focus={selection.ref} scan={scope.scan} />}
      </Box>
    </Paper>
  </Box>;
}

export default function AskPage() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const restored: TurnLocation | undefined = location.state?.turn;
  const archive = useQuery({
    queryKey: ["archived-answer", restored?.archived], enabled: !!restored?.archived, retry: false, gcTime: 0,
    queryFn: () => archivedAnswer<SavedTurn>(restored!.archived!),
  });
  const back = () => setParams(params, { replace: true });
  const history = <ToolHistory tool="ask" extra={items => recentQuestions(items,
    (source, turn) => setParams(askParams(source), { state: { turn } }),
    (key, id) => {
      if (id === restored?.archived) back();
      else window.dispatchEvent(new CustomEvent("osii:question-removed", { detail: key }));
    })} />;
  const home = useWorkbenchHome();
  const providers = useQuery({ enabled: !!home.data && home.data.document_qa !== false || home.isError, queryKey: ["document-qa", "models"], queryFn: models, retry: false, networkMode: "always" });
  const [help, setHelp] = useState(false);
  const modelKey = libraryKey("document-qa:model");
  const [choice, setChoice] = useState(() => {
    try { return sessionStorage.getItem(modelKey) ?? ""; }
    catch { return ""; }
  });
  if (home.data?.document_qa === false) return <Alert severity="info" action={<Button component={Link} to="/chat">Chat</Button>}>
    Document Q&amp;A requires a filesystem library. Use Chat to ask about files in this library.
  </Alert>;
  const scans: Source[] = (home.data?.scans ?? []).map(s => ({
    kind: "scan", id: s.id, label: new Date(s.created_at).toLocaleString(), count: s.files ?? undefined,
    description: "Names, dates and sizes only · " + s.status,
  }));
  const requested = fromSearch(params);
  if (!requested) return <Alert severity="warning" action={<Button onClick={() => setParams({ library: "all" })}>Choose again</Button>}>
    This link does not identify a single source.
  </Alert>;
  const source: SourceKey = requested.kind === "root" && !params.has("library") && !home.data?.documents && scans.length
    ? scans[0] : requested;
  const scope = questionSource(source);
  const picker = <Box sx={{ minWidth: 0, maxWidth: 410, flex: "1 1 220px" }}>
    <SourcePicker label="Ask about" value={source} allowed={["root", "object", "folder", "collection", "selection", "scan"]}
      scans={scans} onPick={next => setParams(askParams(questionSource(next)))} />
  </Box>;
  const model = restored ? providers.data?.models.find(m => m.fingerprint === restored.fingerprint)
    : providers.data?.models.find(m => m.alias === choice) ?? providers.data?.models[0];
  const run = params.get("analysis");
  if (run && !scope.scan) return <Paper variant="outlined" sx={{ p: 2, mx: "auto", maxWidth: 1050 }}>
    <Stack direction="row" gap={1} alignItems="center" sx={{ mb: 1 }}>
      <Button component={Link} to={"/tools/ask?" + askParams(scope)}
        size="small" color="secondary" sx={{ textTransform: "none" }}>← Document Q&amp;A</Button>
      {picker}
      {history}
    </Stack>
    <Analysis key={run} full id={run} scope={scope} />
  </Paper>;
  return <Stack spacing={1.25} sx={{ "& .MuiButton-root": { textTransform: "none" } }}>
    <Stack direction="row" flexWrap="wrap" gap={1} alignItems="center">
      <ToolTitle title="Document Q&A" icon="ask" />
      <IconButton size="small" aria-label="About Document Q&A" aria-expanded={help} onClick={() => setHelp(!help)}>
        <HelpOutline fontSize="small" />
      </IconButton>
      {picker}
      {!!providers.data?.models.length && <TextField select size="small" label="Chat model" value={model?.alias ?? ""} onChange={e => {
        setChoice(e.target.value);
        if (restored) setParams(params, { replace: true });
        try { sessionStorage.setItem(modelKey, e.target.value); }
        catch { /* Browser storage is optional. */ }
      }}
        sx={{ minWidth: 180, maxWidth: 360, flex: 1 }}>
        {providers.data?.models.map(m => <MenuItem key={m.alias} value={m.alias}>{m.name} · {m.model}</MenuItem>)}
      </TextField>}
      {history}
      <Button component={Link} to="/services" size="small" color="secondary">Services</Button>
    </Stack>
    {help && <Alert severity="info" onClose={() => setHelp(false)}>
      Choose a file, folder, Collection or several files together. Changing sources opens a separate conversation.
      {" "}<b>Scans</b> show names, sizes and dates. <b>Processed files</b> can also supply text passages.
      Use <b>{scope.file ? "Examine entire file" : "Examine every file"}</b> for any question that needs all saved text.
      Write a self-contained question. Review the workload and destination before starting in Queue.
      Use the chart button for counts of themes, people in a role or reported figures.
      Open <b>History</b> for all saved questions and analyses across this library. Check the sources before relying on an answer. Only you can submit a queue selection.
      The conversation shows the last 12 exchanges. Earlier answers stay in History in this browser.
    </Alert>}
    {providers.isError && <Issue title="Could not load connections" error={providers.error} check={() => void providers.refetch()} />}
    {providers.data && !model && <Alert severity="info">{restored
      ? "This conversation’s model is unavailable. Choose another model to start a new conversation."
      : "Connect a chat model in Services to ask questions."}</Alert>}
    {restored?.archived && archive.isError ?
      <Alert severity="warning" action={<Button onClick={back}>Back to conversation</Button>}>This saved answer is unavailable.</Alert>
      : home.isPending || providers.isPending || (restored?.archived && archive.isPending) ? <LinearProgress /> :
      <Conversation key={keyOf(source) + ":" + model?.fingerprint + ":" + location.key}
        model={model} scope={scope} restored={restored} archived={archive.data} back={back} />}
  </Stack>;
}
