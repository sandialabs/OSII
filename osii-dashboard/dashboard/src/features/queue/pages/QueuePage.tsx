import { ProgressiveList } from "../../../components/MoreRows";
import { libraryId, libraryKey } from "../../../api/librarySession";
import { useEffect, useState } from "react";
import { Alert, Box, Button, Divider, FormControlLabel, Paper, Stack, Checkbox, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import MonitorHeartOutlined from "@mui/icons-material/MonitorHeartOutlined";
import ViewListOutlined from "@mui/icons-material/ViewListOutlined";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, useLocation, useNavigate, useOutletContext, useSearchParams } from "react-router-dom";
import { createProcessingRun, getQueueActivity, resolveIntake } from "../../../api/queue";
import { buildRunRoute, QUEUE_ACTIVITY_PATH } from "../../../utils/routes";
import type { PickedFile } from "../../../components/discovery/LocationBrowser";
import { RunBuilderButton } from "../components/RunBuilder";
import { FileSelectionPanel } from "../components/FileSelectionPanel";
import { FlowTest, useFlowTesting } from "../components/FlowTest";
import { serviceTestsKey } from "../../admin/serviceTests";
import { IntakeOptions, intakePanel, IntakeStep, IntakeUtilities, ServiceStep } from "../components/IntakeOptions";
import { ProcessingFlowSelect, useProcessingFlows } from "../components/ProcessingFlowSelect";
import { getQuickStart, QuickStartModels, type QuickStart } from "../components/QuickStartModels";

import { restoreIntakeFiles, restoreIntakeFolder, saveIntakeFiles, saveIntakeFolder } from "../intakeSelection";

const quickStartKey = ["quick-intake"];

export function AdvancedQueuePage() {
  return <QueuePage advanced />;
}

export function QueuePage({ advanced = false }: { advanced?: boolean }) {
  const [params] = useSearchParams();
  if (!advanced && params.get("tab") === "activity") return <Navigate to={QUEUE_ACTIVITY_PATH} replace />;
  return <IntakePage advanced={advanced} />;
}

function IntakePage({ advanced }: { advanced: boolean }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const { hash } = useLocation();
  const panel = advanced && intakePanel(hash);
  const [files, setFiles] = useState<PickedFile[]>(restoreIntakeFiles);
  const [folder, setFolder] = useState(restoreIntakeFolder);
  // A restored draft may point to a disconnected drive. Wait for an explicit
  // review before walking a folder unless this tab already has the preview.
  const [reviewFolder, setReviewFolder] = useState(false);
  const replayWelcomeTour = useOutletContext<(() => void) | null>();
  const [params, setParams] = useSearchParams();
  const [savedFlow, setChosenFlow] = useState(() => sessionStorage.getItem(libraryKey("osii:intake-flow")) || "");
  const [withModels, setWithModels] = useState(() => sessionStorage.getItem(libraryKey("osii:intake-models")) !== "false");
  const [starting, setStarting] = useState(false);
  const [notice, setNotice] = useState("");
  const chosenFlow = params.get("flow") ?? savedFlow;
  const flows = useProcessingFlows(advanced);
  const automatic = !advanced || !chosenFlow;
  const selectedFlow = automatic ? undefined : flows.data?.flows.find(flow => flow.id === chosenFlow);
  const testing = useFlowTesting(selectedFlow?.id ?? "");
  const setup = useQuery({ queryKey: quickStartKey, queryFn: getQuickStart, enabled: withModels, retry: false });
  const ready = automatic ? !withModels || (setup.isSuccess && setup.data.ready) : Boolean(selectedFlow && flows.isSuccess);
  const activity = useQuery({ queryKey: ["processing-runs", "activity"], queryFn: ({ signal }) => getQueueActivity(signal) });
  const paths = folder ? [folder.path] : files.map(file => file.path);
  const preview = useQuery({
    queryKey: ["intake", "selected-files", paths, Boolean(folder)],
    queryFn: ({ signal }) => resolveIntake({
      queue_paths: paths, include_subfolders: Boolean(folder), run_extraction: true, metadata_only: true,
      ...(folder ? { source_tree: folder.path, max_files: 10_000, max_total_size_mb: 1024 } : {}),
    }, signal),
    enabled: Boolean(paths.length && (!folder || reviewFolder)),
    retry: false, staleTime: Infinity, refetchOnWindowFocus: false,
  });
  const count = preview.data?.preview.matched_count ?? 0;
  const stopped = preview.data?.preview.stopped_reason;
  const canQueue = ready && preview.isSuccess && !preview.isFetching && count > 0 && !stopped && !starting && !testing;
  // Changing mode keeps the reviewed paths. Starting a new selection must check the disk again.
  const newSelection = () => {
    setNotice("");
    client.removeQueries({ queryKey: ["intake", "selected-files"], type: "inactive" });
  };

  useEffect(() => {
    try { saveIntakeFiles(files); saveIntakeFolder(folder); }
    catch { setNotice("Browser storage is full. Keep this Intake tab open to retain the selection."); }
  }, [files, folder]);

  const onFlowChange = (id: string) => {
    setNotice("");
    setChosenFlow(id);
    if (params.has("flow")) {
      const next = new URLSearchParams(params);
      next.set("flow", id);
      setParams(next, { replace: true });
    }
    try { sessionStorage.setItem(libraryKey("osii:intake-flow"), id); } catch { /* The choice remains in memory. */ }
  };

  const onModelsUpdated = (value: QuickStart) => {
    client.setQueryData(quickStartKey, value);
    void client.resetQueries({ queryKey: serviceTestsKey });
    void client.invalidateQueries({ queryKey: ["admin"] });
    void client.invalidateQueries({ queryKey: ["service-summary"] });
    void client.invalidateQueries({ queryKey: ["service-endpoints"] });
    void client.invalidateQueries({ queryKey: ["tool-catalog"] });
    void client.invalidateQueries({ queryKey: ["processing-flows"] });
    void client.invalidateQueries({ queryKey: ["intake", "readiness"] });
  };

  const queue = async () => {
    if (!canQueue || !preview.data) return;
    setStarting(true);
    setNotice("");
    try {
      const name = folder?.collectionName.trim();
      const run = await createProcessingRun({
        queue_paths: preview.data.resolved_files.map(file => file.path),
        include_subfolders: false, workflow: "intake",
        processing_flow_id: selectedFlow ? selectedFlow.id : withModels ? setup.data?.flow_id ?? "quick-start" : "quick-start:local",
        ...(selectedFlow ? { flow_fingerprint: selectedFlow.fingerprint } : {}),
        extract_mode: "missing",
        ...(folder ? { source_tree: folder.path } : {}),
        ...(name ? { collection: { name } } : {}),
      });
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
      if (folder) {
        setFolder(null);
        try { saveIntakeFolder(null); } catch { /* The run is already queued. */ }
      } else {
        // Further native picks append to the draft. Keep accepted files in the run only.
        setFiles([]);
        try { saveIntakeFiles([]); } catch { /* The run is already queued. */ }
      }
      if (advanced) {
        navigate(QUEUE_ACTIVITY_PATH);
      } else {
        navigate(buildRunRoute(run.id));
      }
    } catch (error) {
      if (selectedFlow) await flows.refetch();
      else if (withModels) await setup.refetch();
      setNotice((error as Error).message);
    } finally {
      setStarting(false);
    }
  };

  const selection = (
    <FileSelectionPanel files={files} folder={folder} advanced={advanced} disabled={starting}
      onFiles={selected => { newSelection(); setFiles(selected); setFolder(null); }}
      onFolder={selected => {
        if (selected?.path !== folder?.path) {
          setReviewFolder(Boolean(selected));
          newSelection();
        }
        setFolder(selected);
        if (selected) setFiles([]);
      }}>
      {folder && preview.isPending && !preview.isFetching &&
        <Button variant="outlined" size="small" sx={{ alignSelf: "start" }} onClick={() => setReviewFolder(true)}>Review folder</Button>}
      {preview.isFetching && <Typography role="status" variant="body2">Checking files…</Typography>}
      {preview.isError && <Alert severity="error" action={<Button onClick={() => void preview.refetch()}>Retry file check</Button>}>{preview.error.message}
        {folder && <> <Link to="/queue?stage=scan">Check library scans in Queue</Link></>}
      </Alert>}
      {stopped && <Alert severity="warning">This selection exceeds 10,000 files or 1 GiB. Choose a smaller subfolder or select files.
        {" "}<Link to="/queue?stage=scan">Open Queue</Link> to scan a large library in the background and choose files from the inventory.
      </Alert>}
      {folder && preview.isSuccess && !stopped && <Stack direction="row" alignItems="center" justifyContent="space-between" gap={1}>
        {count ? <Box component="details" sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
          <Typography component="summary" variant="body2" fontWeight={600} sx={{ cursor: "pointer", display: "list-item" }}>
            {count.toLocaleString()} {count === 1 ? "file" : "files"} · {preview.data.preview.total_size_human}
          </Typography>
          <Box sx={{ maxHeight: 180, overflow: "auto", mt: 1 }}>
            <ProgressiveList items={preview.data.resolved_files} size={50}
              render={file => <Typography key={file.path} variant="body2">{file.display}</Typography>} />
          </Box>
        </Box> : <Typography variant="body2">No files found. Check the library folder or choose a different library.</Typography>}
        <Button size="small" disabled={starting || preview.isFetching} onClick={() => void preview.refetch()}>Refresh</Button>
      </Stack>}
    </FileSelectionPanel>
  );
  const modelToggle = (
    <FormControlLabel sx={{ mr: 0 }} control={<Checkbox color="secondary" size="small" sx={{ py: .5 }} checked={withModels} disabled={starting} onChange={(_, value) => {
      setWithModels(value);
      setNotice("");
      try { sessionStorage.setItem(libraryKey("osii:intake-models"), String(value)); } catch { /* Keep in memory. */ }
    }} />} label={<Typography fontWeight={650} variant="body2">Use models</Typography>} />
  );
  const connections = withModels && <QuickStartModels data={setup.data} loading={setup.isPending} error={setup.error}
    servicesPath={advanced ? "/intake/advanced#services" : "/services"}
    onUpdate={onModelsUpdated} onRefresh={() => void setup.refetch()} />;
  const queueActions = <>
    {activity.data?.worker_available === false && Boolean(activity.data.queued || activity.data.running) && <Alert severity="warning">Worker unavailable. Queued files will wait.</Alert>}
    {notice && <Alert severity="error">{notice}</Alert>}
    <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
      {paths.length > 0 && <Button variant="contained" color="secondary" disabled={!canQueue} onClick={() => void queue()}>
        {starting ? "Queueing…" : `${advanced ? "Queue" : "Process"} ${count && !stopped ? count + " " : ""}${count === 1 && !stopped ? "file" : "files"}`}
      </Button>}
      <Button component={Link} to={QUEUE_ACTIVITY_PATH} size="small" startIcon={<ViewListOutlined />}>Track progress in Queue</Button>
    </Stack>
  </>;

  return (
    <Stack spacing={1.5} sx={{
      maxWidth: 1000, mx: "auto", pb: 4,
      "& .MuiButton-root, & .MuiToggleButton-root": { textTransform: "none" },
      "& .MuiButton-textPrimary, & .MuiButton-outlinedPrimary": { color: "secondary.main" },
    }}>
      <Stack direction="row" alignItems="center" justifyContent="space-between" flexWrap="wrap" gap={1}>
        <Typography component="h1" variant="h5" fontWeight={700} sx={{ mr: "auto" }}>Intake &amp; Setup</Typography>
        {advanced && !panel && <IntakeUtilities />}
        <ToggleButtonGroup size="small" aria-label="Intake mode" exclusive disabled={starting}
          value={advanced ? "advanced" : "simple"} color="secondary"
          sx={{ "& .MuiToggleButton-root": { px: 2, fontWeight: 650 },
            "&& .MuiToggleButton-root.Mui-selected": {
              bgcolor: "secondary.main", color: "secondary.contrastText", "&:hover": { bgcolor: "secondary.dark" },
            } }}
          onChange={(_, mode) => { if (mode) navigate(mode === "advanced" ? "/intake/advanced" : "/intake"); }}>
          <ToggleButton value="simple">Simple</ToggleButton>
          <ToggleButton value="advanced">Advanced</ToggleButton>
        </ToggleButtonGroup>
      </Stack>
      {advanced && replayWelcomeTour && <Button color="secondary" onClick={replayWelcomeTour} sx={{ alignSelf: "start" }}>Replay welcome tour</Button>}
      {panel ? <IntakeOptions panel={panel} onSelect={onFlowChange} /> : <>
        {selection}
        {advanced ? <>
          <Paper variant="outlined">
            <Stack spacing={1} sx={{ px: 2, py: 1.5 }}>
              <IntakeStep number={2} title="Models">
                {automatic && <Box sx={{ ml: 1 }}>{modelToggle}</Box>}
                <Button component={Link} to="/intake/advanced#models" size="small" sx={{ ml: "auto" }}>Model connections</Button>
              </IntakeStep>
              {automatic ? connections : <Typography variant="body2" color="text.secondary" sx={{ pl: { sm: "34px" } }}>
                Saved flows use each processor’s model. Change assignments in Services.
              </Typography>}
            </Stack>
            <Divider />
            <ServiceStep />
            <Divider />
            <Stack spacing={1} sx={{ px: 2, py: 1.5 }}>
              <IntakeStep number={4} title="Choose a flow">
                <Button component={Link} to="/intake/advanced#flows" size="small" sx={{ ml: "auto" }}>Browse flows</Button>
                <Button variant="outlined" component={Link} size="small" to="/admin/processing-flows/new?create=1&from=intake">New flow</Button>
              </IntakeStep>
              <Stack sx={{ pl: { sm: "34px" }, pt: .5 }} spacing={1}>
                <ProcessingFlowSelect automatic value={chosenFlow || ":automatic"}
                  onChange={id => onFlowChange(id === ":automatic" ? "" : id)} />
                {automatic && <Typography variant="body2" color="text.secondary">
                  Automatic reads text for browsing and keyword search{withModels ? " and uses the models above" : ""}. Saved flows can use different readers for each file type.
                </Typography>}
                {flows.isError && <Alert severity="error" action={<Button onClick={() => void flows.refetch()}>Retry</Button>}>{flows.error.message}</Alert>}
                {!automatic && !selectedFlow && flows.isSuccess && <Alert severity="warning">
                  Your saved flow is unavailable. Choose another flow or Automatic.
                </Alert>}
                {selectedFlow && <>
                  <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
                    <FlowTest key={selectedFlow.id + selectedFlow.fingerprint} flow={selectedFlow} busy={testing || starting} />
                    <Button component={Link} to={"/admin/processing-flows/" + encodeURIComponent(selectedFlow.id) + "?from=intake"}>Edit selected flow</Button>
                  </Stack>
                  <Typography variant="caption" color="text.secondary">Test this flow on bundled samples. Model providers may charge for tests.</Typography>
                </>}
              </Stack>
            </Stack>
          </Paper>
          <Paper variant="outlined" sx={{ p: 2 }}>
            <Stack spacing={1}>
              <IntakeStep number={5} title="Review & queue">
                {count > 0 && !stopped && <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>
                  {count.toLocaleString()} {count === 1 ? "file" : "files"} · {preview.data?.preview.total_size_human} · {automatic ? "Automatic" : selectedFlow?.name || "Unavailable flow"}
                </Typography>}
              </IntakeStep>
              {!paths.length && <Typography variant="body2" color="text.secondary">Choose files or review your library to queue a run.</Typography>}
              {paths.length > 0 && !ready && withModels && automatic && setup.isSuccess &&
                <Typography variant="body2" color="text.secondary">Connect or test a model in step 2, or turn off Use models to read text only.</Typography>}
              {queueActions}
              {libraryId() && <>
                <Divider />
                <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
                  <Typography variant="body2" color="text.secondary">Need different flows for different folders or file types?</Typography>
                  <RunBuilderButton source={preview.isSuccess && !stopped && !preview.isFetching
                    ? { paths: preview.data.resolved_files.map(file => file.path), folder: folder?.path } : undefined} />
                </Stack>
              </>}
            </Stack>
          </Paper>
        </> : (
          <Paper component="section" variant="outlined" sx={{ p: 2 }}>
            <Stack spacing={1}>
              <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
                <Typography component="h2" variant="h6" fontWeight={700}>Processing</Typography>
                <Button sx={{ ml: "auto" }} component={Link} to="/services"
                  startIcon={<MonitorHeartOutlined />} size="small">Check services</Button>
              </Stack>
              <Stack direction="row" flexWrap="wrap" alignItems="center" columnGap={3}>
                <Typography variant="body2">Read text for browsing and keyword search</Typography>
                {modelToggle}
              </Stack>
              {connections}
              {queueActions}
            </Stack>
          </Paper>
        )}
      </>}
    </Stack>
  );
}
