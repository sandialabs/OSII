import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Box, Button, Divider, Drawer, IconButton, LinearProgress, ListItemButton,
  ListItemText, MenuItem, Stack, TextField, Typography,
} from "@mui/material";
import ArrowBack from "@mui/icons-material/ArrowBack";
import ChevronRight from "@mui/icons-material/ChevronRight";
import Close from "@mui/icons-material/Close";
import HelpOutline from "@mui/icons-material/HelpOutline";
import TuneOutlined from "@mui/icons-material/TuneOutlined";
import CompareOutlined from "@mui/icons-material/CompareOutlined";
import {
  catalog, countFor, createPlan, getPlan, modes, preparePlan, queuePlan,
  type Catalog, type Method, type Mode, type Plan, type Run, type Target,
} from "../../api/processingOptions";
import { controlProcessingRun } from "../../api/queue";
import { buildFileRoute, buildRunRoute } from "../../utils/routes";
import { useWorkbenchHome } from "../../hooks/useWorkbenchHome";

type Options = Partial<Target> & { planId?: string; outcome?: string; buttonLabel?: string; initialMode?: Mode };
const planKey = (id: string) => ["file-processing-plan", id];
const number = (n: number) => n.toLocaleString();
const files = (n: number) => number(n) + (n === 1 ? " file" : " files");
const active = (run?: Run) => !!run && ["queued", "pending", "running", "resuming", "pausing"].includes(run.status);
const stateLabels: Record<string, string> = {
  missing: "Missing", stale: "Outdated", different: "Other model or settings", current: "Current",
  protected: "Edited by hand", unsupported: "Unsupported file type", no_text: "No saved text", unavailable: "Unavailable",
};
const hints: Record<string, string> = {
  topics: "Keep keywords and add topics with source quotes.",
  summary: "Save a new summary version.",
  document_metadata: "Suggest titles, authors, dates and more.",
  text: "Save an additional text version. Keep the primary text.",
};
function hint(method: Pick<Method, "id" | "output">) {
  return method.id === "firstN" ? "Save the beginning of the text as a summary." : hints[method.output];
}

export function ProcessingOptions({ label = "Entire library", planId, outcome, buttonLabel, initialMode, ...props }: Options) {
  const [open, setOpen] = useState(false);
  const home = useWorkbenchHome();
  if (home.data?.document_qa === false || props.fileIds?.length === 0) return null;
  return <>
    <Button size="small" sx={{ textTransform: "none" }} startIcon={planId ? <CompareOutlined /> : <TuneOutlined />}
      onClick={() => setOpen(true)}>{buttonLabel ?? (planId ? "Compare results" : outcome === "topics" ? "Add AI topics" : outcome === "summary" ? "Write summary" : "Processing options")}</Button>
    {open && <OptionsPanel target={{ label, ...props }} initial={planId} initialMode={initialMode} outcome={outcome} close={() => setOpen(false)} />}
  </>;
}

function OptionsPanel({ target, initial, initialMode, outcome, close }: { target: Target; initialMode?: Mode; initial?: string; outcome?: string; close: () => void }) {
  const [selected, choose] = useState<Method | null>();
  const [plan, show] = useState(initial);
  const [help, explain] = useState(false);
  const query = useQuery({ queryKey: ["file-processing-options"], queryFn: ({ signal }) => catalog(signal),
    enabled: !plan, retry: false, refetchOnWindowFocus: false });
  const data = query.data;
  const methods = data?.methods ?? [];
  const method = selected === undefined && outcome && outcome !== "text"
    ? methods.find(m => m.output === outcome && m.requirements.chat) : selected;
  const recent = data?.recent ?? [];
  const back = !initial && (method || plan);
  const readersOnly = !initial && selected === undefined && outcome === "text";
  return <Drawer open anchor="right" onClose={close} PaperProps={{ role: "dialog",
    "aria-label": "Processing options", sx: { width: "min(100vw, 540px)", "& .MuiButton-root": { textTransform: "none" } } }}>
    <Stack direction="row" alignItems="center" spacing={1} sx={{ px: 2, py: 1 }}>
      {back && <IconButton size="small" aria-label="Back to options" onClick={() => { choose(null); show(undefined); }}><ArrowBack /></IconButton>}
      <Typography component="h2" variant="h6" fontWeight={750} sx={{ flex: 1 }}>Processing options</Typography>
      <IconButton size="small" aria-label="About processing options" aria-expanded={help} onClick={() => explain(!help)}><HelpOutline fontSize="small" /></IconButton>
      <IconButton aria-label="Close processing options" onClick={close}><Close /></IconButton>
    </Stack>
    <Divider />
    <Stack gap={1.5} sx={{ p: 2, overflowY: "auto", overflowWrap: "anywhere" }}>
      {help && <Alert severity="info">
        Choose one result to improve. <strong>Try 5 first</strong> takes the first eligible files in path order.
        Compare previews here or reopen the run in Queue. Remaining files exclude the trial, including any failures.
        Retry failures separately. Edited results stay protected.
      </Alert>}
      {plan ? <Review key={plan} id={plan} focus={initial ? target.fileIds?.[0] : undefined} initialMode={selected === undefined && !initial ? initialMode : undefined} /> : <>
        <Typography variant="body2" color="text.secondary">{target.label}</Typography>
        {query.isFetching && <LinearProgress aria-label="Checking processors" />}
        {query.error && <Alert severity="error" action={<Button onClick={() => void query.refetch()}>Retry</Button>}>{query.error.message}</Alert>}
        {data && !method && !readersOnly && !data.models.some(m => m.capabilities.includes("chat")) &&
          <Alert severity="info" action={<Button component={Link} to="/services">Services</Button>}>Connect a language model for topics, summaries and metadata.</Alert>}
        {method && data ? <Configure method={method} target={target} data={data} show={show} /> : <>
          {readersOnly && data && !methods.some(m => m.kind === "extractor") &&
            <Alert severity="info">No readers available. Check Services.</Alert>}
          {readersOnly && <Button size="small" sx={{ alignSelf: "start" }} startIcon={<ArrowBack />}
            onClick={() => choose(null)}>All processing options</Button>}
          {!readersOnly && !!recent.length && <Box>
            <Heading>Recent runs</Heading>
            {recent.slice(0, 3).map(item => <ListItemButton key={item.id} onClick={() => show(item.id)} sx={{ py: 0, px: 1 }}>
              <ListItemText primary={item.title} secondary={item.source + " · " + new Date(item.created).toLocaleString()} />
              <Typography variant="caption" color="primary" fontWeight={700}>{item.trial && !item.remainder ? "Review trial" : "Compare"}</Typography>
              <ChevronRight fontSize="small" />
            </ListItemButton>)}
          </Box>}
          {(readersOnly ? [true] : [false, true]).map(original => {
            const rows = methods.filter(m => (m.kind === "extractor") === original)
              .sort((a, b) => Number(!!b.requirements.chat) - Number(!!a.requirements.chat));
            return rows.length > 0 && <Box key={String(original)}>
              <Heading>{original ? "Requires originals" : "Use saved text"}</Heading>
              {rows.map(m => <ListItemButton key={m.id} onClick={() => choose(m)} divider sx={{ px: 1, py: 0.25 }}>
                <ListItemText primary={m.id === "firstN" ? "Text excerpt" : m.label}
                  secondary={hint(m) ?? m.id} />
                <ChevronRight color="action" fontSize="small" />
              </ListItemButton>)}
            </Box>;
          })}
          <Button sx={{ alignSelf: "start" }} component={Link} to="/services">Check services and models</Button>
        </>}
      </>}
    </Stack>
  </Drawer>;
}

function Heading({ children }: { children: React.ReactNode }) {
  return <Typography component="h3" variant="subtitle2" fontWeight={750} sx={{ bgcolor: "action.hover", px: 1, py: 0.5, borderRadius: 1 }}>
    {children}
  </Typography>;
}

function Configure({ method, target, data, show }: {
  method: Method; target: Target; data: Catalog; show: (id: string) => void;
}) {
  const client = useQueryClient();
  const [bindings, setBindings] = useState(method.bindings);
  const create = useMutation({ mutationFn: () => createPlan(target, method.id, bindings),
    onSuccess: result => { client.setQueryData(planKey(result.id), result); show(result.id); } });
  const requirements = Object.entries(method.requirements);
  const missing = requirements.some(([key, level]) => level === "required" && !bindings[key]);
  return <>
    <Heading>{method.label}</Heading>
    {hint(method) && <Typography variant="body2">{hint(method)}</Typography>}
    {requirements.map(([key, level]) => {
      const models = data.models.filter(m => m.capabilities.includes(key));
      return <TextField key={key} select size="small" label={key === "chat" ? "Language model" : key + " model"}
        value={bindings[key] ?? ""} disabled={create.isPending || !models.length}
        onChange={event => setBindings({ ...bindings, [key]: event.target.value })}>
        {level !== "required" && <MenuItem value="">Default</MenuItem>}
        {models.map(model => <MenuItem value={model.id} key={model.id}>{model.label}</MenuItem>)}
      </TextField>;
    })}
    {missing && <Alert severity="info" action={<Button component={Link} to="/services">Services</Button>}>
      {method.error || "Choose a model to continue."}
    </Alert>}
    <Typography color="text.secondary" variant="body2">{method.id} · Review eligibility before processing.</Typography>
    {create.error && <Alert severity="error">{create.error.message}</Alert>}
    {create.isPending && <LinearProgress />}
    <Button variant="contained" disabled={create.isPending || missing} onClick={() => create.mutate()}>Review files</Button>
  </>;
}

function Review({ id, initialMode, focus }: { id: string; focus?: string; initialMode?: Mode }) {
  const client = useQueryClient();
  const key = planKey(id);
  const query = useQuery({
    queryKey: key, queryFn: ({ signal }) => getPlan(id, signal), retry: false,
    refetchInterval: q => active(q.state.data?.remainder) || active(q.state.data?.trial) ? 1800 : false,
  });
  const plan = query.data;
  const pending = plan?.counts.pending ?? 0;
  const [problem, setProblem] = useState("");
  useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    preparePlan(id, controller.signal).then(next => {
      if (!controller.signal.aborted) client.setQueryData(planKey(id), next);
    }).catch(error => { if (!controller.signal.aborted) setProblem(error.message); });
    return () => controller.abort();
  }, [client, id, pending, query.dataUpdatedAt]);
  const done = plan?.remainder?.status === "done" || plan?.trial?.status === "done";
  useEffect(() => {
    if (done) void client.invalidateQueries({ predicate: q =>
      ["processing-runs", "scopes", "products", "objects", "enrichments", "workbench-home", "file-processing-options"].includes(String(q.queryKey[0])),
    });
  }, [client, done, plan?.remainder?.status, plan?.trial?.status]);
  if (problem || query.error) return <Alert severity="error" action={<Button onClick={() => { setProblem(""); void query.refetch(); }}>Retry</Button>}>
    {problem || query.error?.message}
  </Alert>;
  if (!plan) return <LinearProgress />;
  return <>
    <Stack>
      <Typography variant="body2" color="text.secondary">{plan.source}</Typography>
      <Typography fontWeight={750}>{plan.title}</Typography>
      <Typography variant="body2">{[plan.method, ...Object.values(plan.targets).map(t => t.alias + (t.model ? " · " + t.model : ""))].join(" · ")}</Typography>
    </Stack>
    {pending ? <>
      <LinearProgress />
      <Typography variant="body2">Checking saved results · {number(pending)} left</Typography>
    </> : <ReviewedPlan plan={plan} initialMode={initialMode} focus={focus} />}
  </>;
}

function ReviewedPlan({ plan, initialMode, focus }: { plan: Plan; focus?: string; initialMode?: Mode }) {
  const client = useQueryClient();
  const { counts, trial, remainder } = plan;
  const [choice, choose] = useState<Mode>(initialMode ?? "missing");
  const mode = plan.mode ?? choice;
  const count = countFor(counts, mode);
  const left = count - (trial?.total ?? 0);
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  const [confirm, setConfirm] = useState<"sample" | "full" | null>(null);
  const queue = useMutation({
    mutationFn: (sample: boolean) => queuePlan(plan.id, mode, sample),
    onSuccess: result => {
      client.setQueryData(planKey(plan.id), result);
      setConfirm(null);
      void client.invalidateQueries({ queryKey: ["file-processing-options"] });
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
    },
  });
  const canQueue = !remainder && (!trial || trial.status === "done") && left > 0;
  const trialSize = Math.min(5, count);
  const sample = confirm === "sample";
  return <>
    {!trial && !remainder && <>
      <Heading>{files(total)} reviewed</Heading>
      <Box sx={{ display: "grid", gridTemplateColumns: "1fr auto", gap: 0.5, px: 1 }}>
        {Object.keys(stateLabels).filter(key => counts[key]).map(key =>
          <Box key={key} sx={{ display: "contents" }}>
            <Typography variant="body2">{stateLabels[key]}</Typography>
            <Typography variant="body2" align="right" fontWeight={650}>{number(counts[key])}</Typography>
          </Box>)}
      </Box>
      {!!plan.previous.length && <Typography variant="caption" color="text.secondary">
        Previous · {plan.previous.map(([name, n]) => name + " (" + number(n) + ")").join(", ")}
      </Typography>}
      <TextField select label="Process" size="small" value={mode} disabled={queue.isPending}
        onChange={event => { choose(event.target.value as Mode); setConfirm(null); }}>
        {(Object.keys(modes) as Mode[]).map(key => <MenuItem key={key} value={key}>{modes[key]} · {number(countFor(counts, key))}</MenuItem>)}
      </TextField>
      <Typography variant="body2"><strong>{files(count)} selected</strong> · {number(total - count)} skipped</Typography>
      {count === 0 && <Alert severity="info">{countFor(counts, "all") ? "Choose another option to revisit saved results." : "No eligible files."}</Alert>}
    </>}
    {trial && <Results key={trial.id} title="Trial" run={trial} plan={plan} focus={focus} />}
    {remainder && <Results key={remainder.id} title={trial ? "Remaining files" : "Files"} run={remainder} plan={plan} focus={focus} />}
    {trial && !remainder && <Typography variant="body2" color="text.secondary">
      {files(trial.total)} in trial · {number(left)} remaining · {number(total - count)} skipped
    </Typography>}
    {canQueue && <>
      {!!Object.keys(plan.targets).length && <Typography variant="body2" color="text.secondary">
        {plan.kind === "extractor" ? "File content" : "Saved text"} goes to the selected model. Provider charges may apply.
      </Typography>}
      {queue.error && <Alert severity="error">{queue.error.message}</Alert>}
      {!confirm ? <Stack direction="row" gap={1} flexWrap="wrap">
        {!trial && count > 1 && <Button variant="contained" disabled={queue.isPending} onClick={() => setConfirm("sample")}>
          Try {trialSize} first
        </Button>}
        {(trial || left > 5 || count === 1) && <Button variant={trial || count === 1 ? "contained" : "outlined"} disabled={queue.isPending}
          onClick={() => setConfirm("full")}>{trial ? "Queue remaining " + number(left) : "Queue " + files(left)}</Button>}
      </Stack> : <Stack spacing={1}>
        <Heading>{plan.title} · {files(sample ? trialSize : left)}</Heading>
        {sample && <Box component="ol" sx={{ pl: 3, my: 0, typography: "body2" }}>
          {plan.samples[mode]?.map((path, i) => <li key={i}>{path}</li>)}
        </Box>}
        <Typography variant="body2">{modes[mode]}{trial ? ". Trial files stay out of this run." : "."}</Typography>
        <Stack direction="row" gap={1}>
          <Button variant="contained" disabled={queue.isPending} onClick={() => queue.mutate(sample)}>{sample ? "Queue " + files(trialSize) : "Confirm queue"}</Button>
          <Button disabled={queue.isPending} onClick={() => setConfirm(null)}>Cancel</Button>
        </Stack>
      </Stack>}
      {queue.isPending && <LinearProgress />}
    </>}
  </>;
}

function Results({ plan, run, title, focus }: { plan: Plan; run: Run; title: string; focus?: string }) {
  const client = useQueryClient();
  const [index, select] = useState(() => focus ? run.examples.findIndex(e => e.file_id === focus) : 0);
  const control = useMutation({
    mutationFn: (action: "retry" | "resume") => controlProcessingRun(run.id, action),
    onSuccess: () => client.invalidateQueries({ queryKey: planKey(plan.id) }),
  });
  const example = run.examples[index];
  return <Stack spacing={1}>
    <Heading>{title} · {run.status === "done" && run.failed ? "Completed with issues" : run.status} · {number(run.completed)} / {number(run.total)}</Heading>
    {active(run) && <LinearProgress />}
    {run.status === "cancelled" && <Alert severity="info">Cancelled. Review a new plan to pick up missing results.</Alert>}
    {!!(run.failed || run.error || control.error) && <Alert severity="warning">
      {control.error?.message || run.error || (number(run.failed) + " failed. Retry separately.")}
    </Alert>}
    <Stack direction="row" spacing={1}>
      <Button size="small" component={Link} to={buildRunRoute(run.id)}>View run</Button>
      {example && <Button size="small" component={Link} to={buildFileRoute({ fileId: example.file_id })}>Open file</Button>}
      {run.status === "paused" && <Button size="small" onClick={() => control.mutate("resume")} disabled={control.isPending}>Resume</Button>}
      {(run.status === "error" || (run.failed > 0 && run.status === "done")) &&
        <Button size="small" disabled={control.isPending} onClick={() => control.mutate("retry")}>Retry failed</Button>}
    </Stack>
    {index < 0 && !!run.examples.length && <Stack direction="row" alignItems="center" gap={1}>
      <Typography variant="body2">This file is outside this run’s saved previews.</Typography>
      <Button size="small" onClick={() => select(0)}>Browse run previews</Button>
    </Stack>}
    {example && <TextField size="small" label="Compare results" select value={index}
      onChange={event => select(Number(event.target.value))}>
      {run.examples.map((item, i) => <MenuItem key={item.file_id} value={i}>
        {i+1}. {item.display} · {item.status}
      </MenuItem>)}
    </TextField>}
    {example?.error && <Alert severity="error">{example.error}</Alert>}
    {example?.note && <Alert severity="info">{example.note}</Alert>}
    {example?.status === "done" && <Box aria-label="Result previews" sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, gap: 1 }}>
      {(["before", "after"] as const).map(side => <Box key={side} sx={{ p: 1, borderRadius: 1, minWidth: 0,
        border: 1, borderColor: side === "before" ? "divider" : "primary.main" }}>
        <Typography variant="body2" fontWeight={700}>{side === "before" ? "Before" : "After"}</Typography>
        <Typography variant="caption" color="text.secondary">{side === "before" ?
          example.previous ?? (plan.output === "topics" && example.before ? "Keywords" : "") : plan.targets.chat?.model ?? plan.title}</Typography>
        <Typography variant="body2" sx={{ whiteSpace: "pre-wrap", maxHeight: "26vh", overflowY: "auto" }}>
          {example[side] || "No saved result"}
        </Typography>
      </Box>)}
    </Box>}
  </Stack>;
}
