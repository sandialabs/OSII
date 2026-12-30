import { ProgressiveList } from "../../../components/MoreRows";
import { useState } from "react";
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Divider, IconButton,
  LinearProgress, ListSubheader, MenuItem, Paper, Stack, TextField, Tooltip, Typography,
} from "@mui/material";
import { AccountTreeOutlined, ArrowForwardRounded, Close, ContentCopy, FolderOpenOutlined, InsertDriveFileOutlined } from "@mui/icons-material";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { libraryId } from "../../../api/librarySession";
import { librariesKey, listLibraries } from "../../../api/libraries";
import { createProcessingRun, getIntakeReadiness, resolveIntake } from "../../../api/queue";
import type { CapabilityReadiness } from "../../../api/types";
import { LocationBrowser } from "../../../components/discovery/LocationBrowser";
import { sourceCompatibility, sourceExtension } from "../../../domain/fileCompatibility";
import { buildRunRoute, QUEUE_ACTIVITY_PATH } from "../../../utils/routes";
import { FlowSteps, useProcessingFlows, type ProcessingFlow } from "./ProcessingFlowSelect";

type Source = { paths: string[]; folder?: string };
type Branch = {
  source: Source;
  extension: string;
  choice: string;
  queued?: { id: string; paths: string[] };
};
const extensionOf = (path: string) => sourceExtension(path) ?? "(no extension)";
const newBranch = (source: Source): Branch => ({ source, extension: "", choice: "" });

function planBranch(branch: Branch, readers: CapabilityReadiness[], flows: ProcessingFlow[]) {
  const { source, extension, choice } = branch;
  const reader = readers.find(item => "reader/" + item.id === choice && item.available);
  const flow = flows.find(item => "flow/" + item.id === choice);
  const types = reader?.descriptor?.capabilities ?? reader?.capabilities;
  const frozen = branch.queued && new Set(branch.queued.paths);
  const available = new Map<string, number>();
  const included: string[] = [];
  const excluded: string[] = [];
  for (const path of source.paths) {
    const suffix = extensionOf(path);
    available.set(suffix, (available.get(suffix) ?? 0) + 1);
    const matches = (!extension || suffix === extension) && (flow
      ? flow.routes.some(rule => rule.extensions.some(ext => ext === "*" || ext.toLowerCase() === suffix))
      : !reader || sourceCompatibility({ filename: path }, types ?? {}) === "supported");
    ((frozen ? frozen.has(path) : matches) ? included : excluded).push(path);
  }
  return { ...branch, available, reader, flow, included, excluded };
}

function FileList({ label, paths }: { label: string; paths: string[] }) {
  const [open, setOpen] = useState(false);
  if (!paths.length) return null;
  const limit = 50;
  return <Box component="details" sx={{ minWidth: 0, fontSize: 13 }}
    onToggle={event => setOpen(event.currentTarget.open)}>
    <Box component="summary" sx={{ cursor: "pointer", color: "secondary.main", fontWeight: 600 }}>
      {label} ({paths.length.toLocaleString()})
    </Box>
    {open && <>
      <Box sx={{ maxHeight: 150, overflow: "auto", overflowWrap: "anywhere", p: 1 }}>
        <ProgressiveList items={paths} size={limit} render={path => <div key={path}>{path}</div>} />
      </Box>
    </>}
  </Box>;
}

export function RunBuilderButton({ source }: { source?: Source }) {
  const [open, setOpen] = useState(false);
  if (!libraryId()) return null;
  return <>
    <Button variant="outlined" size="small" color="secondary" startIcon={<AccountTreeOutlined />} onClick={() => setOpen(true)}>
      Build runs
    </Button>
    {open && <RunBuilder initial={source} onClose={() => setOpen(false)} />}
  </>;
}

function RunBuilder({ initial, onClose }: { initial?: Source; onClose: () => void }) {
  const client = useQueryClient();
  const libraries = useQuery({ queryKey: librariesKey, queryFn: listLibraries });
  const library = libraries.data?.items.find(item => item.id === libraryId());
  const readiness = useQuery({ queryKey: ["intake", "readiness"], queryFn: getIntakeReadiness, refetchOnWindowFocus: false });
  const flows = useProcessingFlows();
  const readers = readiness.data?.extractors ?? [];
  const [branches, setBranches] = useState<Branch[]>(() => initial?.paths.length ? [newBranch(initial)] : []);
  const [picker, setPicker] = useState<"files" | "folder">();
  const [progress, setProgress] = useState("");
  const busy = Boolean(progress);
  const [menu, setMenu] = useState<number>();
  const [retry, setRetry] = useState<Source>();
  const [error, setError] = useState("");
  const [failedBranch, setFailedBranch] = useState<number>();
  const plans = branches.map(branch => planBranch(branch, readers, flows.data?.flows ?? []));
  const pending = plans.filter(plan => !plan.queued);
  const assigned = new Set<string>();
  const overlaps = new Set<string>();
  const reviewed = new Set<string>();
  for (const plan of plans) {
    for (const path of plan.source.paths) reviewed.add(path);
    if (!plan.reader && !plan.flow && !plan.queued) continue;
    for (const path of plan.included) {
      if (assigned.has(path)) overlaps.add(path);
      assigned.add(path);
    }
  }
  const unassigned = plans.findIndex(plan => !plan.queued && !plan.reader && !plan.flow);
  const unmatched = plans.findIndex(plan => !plan.queued && !plan.included.length);
  const remaining = unassigned < 0 ? [...reviewed].filter(path => !assigned.has(path)) : [];
  const choose = (index: number) => {
    document.getElementById("run-method-" + index)?.scrollIntoView({ block: "nearest" });
    setMenu(index);
  };
  const ready = !busy && pending.length > 0 && !overlaps.size
    && pending.every(plan => plan.included.length && (plan.reader || plan.flow));
  const update = (index: number, change: Partial<Branch>) => {
    setError("");
    setFailedBranch(undefined);
    setBranches(current => current.map((branch, i) => i === index ? { ...branch, ...change } : branch));
  };
  const add = async (source: Source) => {
    setPicker(undefined);
    setRetry(undefined);
    setFailedBranch(undefined);
    setError("");
    setProgress("Checking selection…");
    try {
      const result = await resolveIntake({
        queue_paths: source.paths, source_tree: source.folder, include_subfolders: Boolean(source.folder),
        metadata_only: true, max_files: 10_000, max_total_size_mb: 1024,
      });
      if (result.preview.stopped_reason) throw new Error("Choose a smaller folder. A branch can include up to 10,000 files and 1 GiB.");
      if (!result.resolved_files.length) throw new Error("No files were found in this selection.");
      const paths = result.resolved_files.map(file => file.path);
      setBranches(current => [...current, newBranch({ paths, folder: source.folder })]);
    } catch (error) {
      setRetry(source);
      setError((error as Error).message);
    }
    finally { setProgress(""); }
  };
  const submit = async () => {
    if (!ready) return;
    setRetry(undefined);
    setProgress("Queuing runs…");
    setError("");
    let current = 0;
    try {
      // Keep accepted branches locked if a subsequent submission fails.
      for (const [index, plan] of plans.entries()) {
        if (plan.queued) continue;
        current = index;
        const { included, reader, flow } = plan;
        const run = await createProcessingRun({
          workflow: "intake", queue_paths: included, source_tree: plan.source.folder, include_subfolders: false,
          ...(reader ? {
            run_extraction: true, extract_mode: "reprocess", extraction_policy: "save_variant", build_embeddings: false,
            extractor_overrides: Object.fromEntries(included.map(path => [extensionOf(path), reader.id])),
          } : { processing_flow_id: flow!.id, flow_fingerprint: flow!.fingerprint, extract_mode: "missing" }),
        });
        update(index, { queued: { id: run.id, paths: included } });
      }
    } catch (error) {
      setFailedBranch(current);
      setError("Branch " + (current + 1) + " could not be confirmed. " + (error as Error).message);
      void client.invalidateQueries({ queryKey: ["processing-flows"] });
    } finally {
      setProgress("");
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
    }
  };
  const split = (index: number) => {
    const { source, extension, available, included } = plans[index];
    const assignedTypes = new Set(plans.filter(item => item.source === source).map(item => item.extension));
    const types = [...available.keys()].filter(type => !assignedTypes.has(type)).sort();
    const first = extension || (included.length ? extensionOf(included[0]) : types[0]);
    const next = types.find(type => type !== first);
    setBranches(current => [...current.map((branch, i) =>
      i === index ? { ...branch, extension: first || "" } : branch),
      { ...newBranch(source), extension: next ?? "" }]);
  };
  const loadError = libraries.error || readiness.error || flows.error;
  return <Dialog fullWidth maxWidth="lg" open onClose={busy ? undefined : onClose} aria-labelledby="build-runs-title"
    sx={{ "& .MuiButton-root": { textTransform: "none" }, "& .MuiDialog-paper": { m: { xs: 1, md: 4 }, width: "100%" } }}>
    <DialogTitle id="build-runs-title" sx={{ display: "flex", alignItems: "center", gap: 1, pb: 1 }}>
      <AccountTreeOutlined color="secondary" /> Build runs
      <IconButton aria-label="Close builder" disabled={busy} onClick={onClose} sx={{ ml: "auto" }}><Close /></IconButton>
    </DialogTitle>
    <DialogContent>
      <Paper variant="outlined" sx={{ p: 1.5, bgcolor: "#f3f8fa", borderLeft: "4px solid", borderLeftColor: library?.color }}>
        <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
          <Box sx={{ flex: "1 1 200px", overflowWrap: "anywhere" }}>
            <Typography fontWeight={700}>{library?.emoji} {library?.name}</Typography>
            <Typography variant="caption" color="text.secondary">{library?.path}</Typography>
          </Box>
          <Button color="secondary" variant={plans.length ? "outlined" : "contained"} disabled={busy || !library} startIcon={<FolderOpenOutlined />}
            onClick={() => setPicker("folder")}>Add folder</Button>
          <Button color="secondary" variant="outlined" disabled={busy || !library} startIcon={<InsertDriveFileOutlined />}
            onClick={() => setPicker("files")}>Add files</Button>
        </Stack>
      </Paper>
      {(busy || readiness.isLoading || flows.isLoading) && <LinearProgress />}
      {!plans.length && !busy && <Stack direction={{ xs: "column", sm: "row" }} alignItems="center" justifyContent="center"
        spacing={2} sx={{ mt: 2, py: 4, border: "1px dashed #b4cdd4", borderRadius: 2, bgcolor: "#fbfdfe" }}>
        {["Choose files", "Choose processing", "Review & queue"].map((label, index) =>
          <Stack key={label} direction="row" alignItems="center" spacing={1}>
            {index > 0 && <ArrowForwardRounded sx={{ color: "#75979d", display: { xs: "none", sm: "block" } }} />}
            <Chip size="small" label={index + 1} color="secondary" variant="outlined" />
            <Typography variant="body2" fontWeight={600}>{label}</Typography>
          </Stack>)}
      </Stack>}
      {loadError && <Alert severity="warning" action={<Button color="inherit" onClick={() => {
        if (libraries.error) void libraries.refetch();
        if (readiness.error) void readiness.refetch();
        if (flows.error) void flows.refetch();
      }}>Retry</Button>}>{loadError.message}</Alert>}
      {picker && library && <LocationBrowser open initialPath={library.path} boundaryPath={library.path}
        foldersOnly={picker === "folder"} folderTree={picker === "folder"} onClose={() => setPicker(undefined)}
        onFolder={folder => void add({ paths: [folder], folder })} onFiles={files => void add({ paths: files.map(file => file.path) })} />}
      <Box sx={{ ml: { xs: 1, md: 3 }, pl: { xs: 1.5, md: 3 }, borderLeft: 2, borderColor: "#aacad0" }}>
        {plans.map(({ source, extension, choice, available, included, excluded, reader, flow, queued }, index) => {
          const run = queued?.id;
          const locked = busy || Boolean(run);
          const icons = { color: "#648995", transform: { xs: "rotate(90deg)", md: "none" }, justifySelf: "center" };
          return <Box key={index} sx={{ pt: 2, position: "relative", "&:before": { content: '""', position: "absolute",
            top: 46, right: "100%", width: { xs: 12, md: 24 }, height: 2, bgcolor: "#aacad0" } }}>
            <Paper component="section" aria-label={"Branch " + (index + 1)} variant="outlined" sx={{ p: 1.5,
              borderColor: error && failedBranch === index ? "error.main" : run ? "success.main" : "#c8dbe0" }}>
              <Box sx={{ display: "grid", alignItems: "center", gap: 1, gridTemplateColumns: {
                xs: "minmax(0,1fr)", md: "minmax(0,1fr) 24px 150px 24px minmax(0,1.6fr) 112px" } }}>
                <Box minWidth={0}>
                  <Typography variant="overline" color="secondary" lineHeight={1}>Branch {index + 1}</Typography>
                  <Typography variant="body2" fontWeight={700} sx={{ overflowWrap: "anywhere" }} title={source.folder}>
                    {source.folder === library?.path && source.folder ? "Entire library" : source.folder?.split(/[\\/]/).filter(Boolean).pop() || "Selected files"} · {source.paths.length.toLocaleString()}
                  </Typography>
                  {source.folder && <Typography component="div" color="text.secondary" variant="caption" noWrap title={source.folder}>{source.folder}</Typography>}
                </Box>
                <ArrowForwardRounded sx={icons} />
                <TextField select label="File type" size="small" value={extension || "*"} disabled={locked}
                  onChange={event => update(index, { extension: event.target.value === "*" ? "" : event.target.value })}>
                  <MenuItem value="*">All types</MenuItem>
                  {[...available].sort().map(([ext, count]) => <MenuItem value={ext} key={ext}>{ext} ({count})</MenuItem>)}
                </TextField>
                <ArrowForwardRounded sx={icons} />
                <TextField select label="Reader or flow" id={"run-method-" + index} size="small" value={choice}
                  disabled={locked} color="secondary" required InputLabelProps={{ shrink: true }}
                  SelectProps={{ displayEmpty: true, open: menu === index, onOpen: () => setMenu(index),
                    onClose: () => setMenu(undefined), MenuProps: { autoFocus: true } }}
                  sx={!choice ? { "& .MuiOutlinedInput-notchedOutline": { borderColor: "secondary.main", borderWidth: 2 } } : {}}
                  onChange={event => update(index, { choice: event.target.value })}>
                  <MenuItem disabled value="">Choose processing…</MenuItem>
                  <ListSubheader>Saved flows</ListSubheader>
                  {flows.data?.flows.map(item => <MenuItem key={item.id} value={"flow/" + item.id}>{item.name}</MenuItem>)}
                  <ListSubheader>One-time reader</ListSubheader>
                  {readers.map(item => {
                    const types = item.descriptor?.capabilities ?? item.capabilities;
                    const supported = [...available.keys()].some(ext => (!extension || extension === ext)
                      && sourceCompatibility({ filename: "file" + ext }, types ?? {}) === "supported");
                    return <MenuItem key={item.id} value={"reader/" + item.id} disabled={!item.available || !supported}>
                      {item.display_name}
                    </MenuItem>;
                  })}
                </TextField>
                <Stack direction="row" alignItems="center" gap={.5}>

                  {!run && <>
                    <Tooltip describeChild title="Add another file type from the same selection">
                      <span><Button size="small" aria-label="Split branch" color="secondary" startIcon={<ContentCopy />}
                        disabled={busy || available.size < 2} onClick={() => split(index)}>Split</Button></span>
                    </Tooltip>
                    <IconButton size="small" aria-label="Remove branch" disabled={busy}
                      onClick={() => { setError(""); setBranches(current => current.filter((_, i) => i !== index)); }}><Close fontSize="small" /></IconButton>
                  </>}
                </Stack>
              </Box>
              <Divider sx={{ my: 1.25 }} />
              <Stack spacing={1}>
                <Stack direction="row" flexWrap="wrap" alignItems="center" gap={1}>
                  {!choice && <Typography variant="body2" color="text.secondary">
                    Choose a saved flow for multiple steps or a one-time reader for text only.
                  </Typography>}
                  {choice && <Chip label={included.length.toLocaleString() + " matched"} size="small"
                    color={included.length ? "secondary" : "warning"} variant="outlined" />}
                  {reader && <Typography variant="body2">Read text once. Keep existing text and save any new version separately.</Typography>}
                  {flow && <><FlowSteps flow={flow} />{flow.description && <Typography variant="caption" color="text.secondary">{flow.description}</Typography>}</>}
                </Stack>
                {choice && !included.length && <Alert severity="warning">No files match. Change the file type or choose a different reader.</Alert>}
                <Stack direction="row" gap={2} flexWrap="wrap" alignItems="start">
                  <FileList label={choice ? "Included" : "Review files"} paths={included} />
                  <FileList label="Outside this branch" paths={excluded} />
                  {run && <Button component={Link} color="success" size="small" to={buildRunRoute(run)}>Queued · View run</Button>}
                </Stack>
              </Stack>
            </Paper>
          </Box>;
        })}
      </Box>
      {overlaps.size > 0 && <Alert severity="warning" sx={{ mt: 2 }}>Some files appear in multiple runs. Give each file one branch.
        <FileList label="Overlapping files" paths={[...overlaps]} /></Alert>}
      {error && <Alert severity="error" sx={{ mt: 2 }} action={retry &&
        <Button color="inherit" onClick={() => void add(retry)}>Retry selection</Button>}>{error}</Alert>}
      {!!plans.length && !pending.length && <Alert severity="success" sx={{ mt: 2 }}>All runs queued.</Alert>}
      <Box mt={2}><FileList label="Outside all runs" paths={remaining} /></Box>
    </DialogContent>
    <DialogActions sx={{ flexWrap: "wrap", p: 2, gap: 1, borderTop: 1, borderColor: "divider" }}>
      <Typography role="status" variant="body2" fontWeight={700} mr="auto">
        {progress || (!plans.length ? "1 · Add a folder or files" :
          unassigned >= 0 ? reviewed.size.toLocaleString() + " selected · Choose processing for branch " + (unassigned + 1) :
          overlaps.size ? "Resolve overlapping files" : unmatched >= 0 ? "No matches in branch " + (unmatched + 1) :
          assigned.size.toLocaleString() + " of " + reviewed.size.toLocaleString() + " files assigned")}
      </Typography>
      <Button color="secondary" disabled={busy} onClick={onClose}>Close</Button>
      {unassigned >= 0 ? <Button variant="contained" color="secondary" disabled={busy}
        endIcon={<ArrowForwardRounded />} onClick={() => choose(unassigned)}>Choose processing</Button> :
        plans.length && !pending.length ? <Button variant="contained" component={Link} to={QUEUE_ACTIVITY_PATH} onClick={onClose}>View Queue</Button> :
        !!plans.length && <Button variant="contained" color="secondary" disabled={!ready} sx={{ "&.Mui-disabled": { bgcolor: "#e7ecef", color: "#53636c" } }} onClick={() => void submit()}>
          {pending.length ? "Queue " + pending.length + (pending.length === 1 ? " run" : " runs") : "Queue runs"}
        </Button>}
    </DialogActions>
  </Dialog>;
}
