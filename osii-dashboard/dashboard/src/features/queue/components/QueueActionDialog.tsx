import { useState } from "react";
import {
  Alert, Autocomplete, Button, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, LinearProgress, MenuItem, Radio, RadioGroup, Stack, TextField, Typography,
} from "@mui/material";
import { useMutation, useQuery } from "@tanstack/react-query";
import { findCatalogFiles, queueObjectExtraction } from "../../../api/objects";
import { runCollectionSynthesis, runObjectSynthesis } from "../../../api/jobs";
import { createProcessingRun, queueSavedFileEmbeddings, type QueueStage } from "../../../api/queue";
import type { ScopeDescribeRequest } from "../../../api/types";
import { ScopePicker } from "../../../components/discovery/ScopePicker";
import { sourceExtension } from "../../../domain/fileCompatibility";
import { ToolActionPanel } from "../../files/components/ToolActionPanel";
import { actionLabels, hasQueueScope, QueueActionMap, useQueueActions, type QueueTarget } from "./QueueActionMap";

const scopeLabels = { object: "File", folder: "Folder", collection: "Collection", root: "Library" };
const emptyScope: Record<ScopeDescribeRequest["scope_type"], ScopeDescribeRequest> = {
  object: { scope_type: "object", file_id: "" },
  folder: { scope_type: "folder", folder_id: "" },
  collection: { scope_type: "collection", collection_id: "" },
  root: { scope_type: "root" },
};

export function QueueActionDialog({ target, initialStage, onClose, onQueued }: {
  target: QueueTarget | null;
  initialStage?: QueueStage;
  onClose: () => void;
  onQueued: (runId: string) => void;
}) {
  const [scope, setScope] = useState(target ? target.scope : emptyScope.object);
  const [file, setFile] = useState<Awaited<ReturnType<typeof findCatalogFiles>>["items"][number] | null>(null);
  const [search, setSearch] = useState("");
  const [choice, setChoice] = useState("");
  const [stage, setStage] = useState(initialStage);
  const files = useQuery({
    queryKey: ["queue-target-files", search],
    queryFn: ({ signal }) => findCatalogFiles(search, signal),
    enabled: !target && scope?.scope_type === "object",
  });
  const filename = file?.filename ?? target?.name;
  const { actions, catalog, document, kind: type } = useQueueActions(target ?? { scope, path: null, name: filename ?? "" });
  const selected = actions.find(option => option.stage === stage);
  const methods = selected?.methods ?? [];
  const embed = stage === "embedding" && !selected?.reason;
  const method = methods.find(item => item.id === choice) ?? (methods.length === 1 ? methods[0] : undefined);
  const scopeTool = method?.execution === "scope";
  const job = useMutation({
    mutationFn: async () => {
      const sourceId = scope?.scope_type === "object" ? scope.file_id : "";
      if (embed) return (await queueSavedFileEmbeddings(sourceId ? [sourceId] : undefined)).run_id;
      if (!method) throw new Error("Choose an action.");
      if (method.action === "summary.write" && scope?.scope_type === "collection") {
        return (await runCollectionSynthesis(scope.collection_id, { synthesizer_name: method.id })).run_id;
      }
      if (method.action === "summary.write" && sourceId) {
        return (await runObjectSynthesis(sourceId, { synthesizer_name: method.id })).run_id;
      }
      if (method.action === "text.read" && sourceId && document) {
        return (await queueObjectExtraction(sourceId, { extractor_name: method.id, extraction_policy: "save_variant" })).id;
      }
      if (method.action === "text.read" && target?.path) {
        const run = await createProcessingRun({
          queue_paths: [target.path], include_subfolders: false, workflow: "library",
          run_extraction: true, extract_mode: "reprocess", extraction_policy: "save_variant",
          extractor_overrides: { [sourceExtension(filename) ?? "(no extension)"]: method.id },
          build_embeddings: false,
        });
        return run.id;
      }
      throw new Error("Choose a compatible file or scope.");
    },
    onSuccess: onQueued,
  });
  const chooseScope = (next: ScopeDescribeRequest) => {
    setScope(next);
    setFile(null);
    setSearch("");
    setStage(undefined);
    setChoice("");
    job.reset();
  };
  const locked = job.isPending;
  return <Dialog open onClose={locked ? undefined : onClose} fullWidth maxWidth="sm">
    <DialogTitle>{initialStage ? actionLabels[initialStage] : "Queue action"}</DialogTitle>
    <DialogContent>
      <Stack spacing={1.5} sx={{ pt: 1 }}>
        {target ? <Typography variant="subtitle2" sx={{ overflowWrap: "anywhere" }}>{target.name}</Typography> : <>
          <TextField select size="small" label="Scope" value={type} disabled={locked}
            onChange={event => chooseScope(emptyScope[event.target.value as typeof type])}>
            {Object.entries(scopeLabels).map(([kind, label]) => <MenuItem key={kind} value={kind}>{label}</MenuItem>)}
          </TextField>
          {type === "object" ? <Autocomplete size="small" options={files.data?.items ?? []} value={file} loading={files.isFetching}
            disabled={locked} filterOptions={options => options} getOptionLabel={option => option.filename}
            isOptionEqualToValue={(a, b) => a.file_id === b.file_id} getOptionKey={option => option.file_id}
            onInputChange={(_, input, reason) => { if (reason === "input" || reason === "clear") setSearch(input); }}
            onChange={(_, item) => {
              setFile(item);
              setScope({ scope_type: "object", file_id: item?.file_id ?? "" });
              setStage(undefined);
              setChoice("");
              job.reset();
            }}
            renderInput={params => <TextField {...params} label="Find a saved file" />}
            renderOption={(props, option) => <li {...props} key={option.file_id}><Stack minWidth={0}>
              <Typography variant="body2">{option.filename}</Typography>
              <Typography variant="caption" color="text.secondary" noWrap>{option.source_relpath}</Typography>
            </Stack></li>} />
            : scope && scope.scope_type !== "root" && <ScopePicker value={scope} onChange={chooseScope} allowedTypes={[scope.scope_type]} disabled={locked} />}
        </>}
        {catalog.isPending && <LinearProgress aria-label="Loading actions" />}
        {(catalog.error || files.error || job.error) && <Alert severity="error">{(catalog.error || files.error || job.error)?.message}</Alert>}
        {!initialStage && hasQueueScope(scope) && <QueueActionMap actions={actions} value={stage} disabled={locked}
          onChoose={next => { setStage(next); setChoice(""); job.reset(); }} />}
        {selected?.reason && <Typography variant="body2" color="text.secondary">{selected.reason}</Typography>}
        {!selected?.reason && methods.length > 1 && <RadioGroup aria-label="Processor" value={choice}
          onChange={event => { setChoice(event.target.value); job.reset(); }}>
          {methods.map(item => <FormControlLabel key={item.id} value={item.id} disabled={locked}
            control={<Radio size="small" sx={{ p: 0.5 }} />} label={item.label} sx={{ mx: 0 }} />)}
        </RadioGroup>}
        {!selected?.reason && methods.length === 1 && <Typography variant="body2" color="text.secondary">{methods[0].label}</Typography>}
        {scope && scopeTool && !selected?.reason && <ToolActionPanel key={`${JSON.stringify(scope)}:${method.id}`} scope={scope}
          action={method.action} methodId={method.id} onQueued={onQueued} compact />}
        {method?.action === "text.read" && !scopeTool && <Typography variant="caption" color="text.secondary">
          {document ? "Saves another extraction version." : "Reads text from the original."}
        </Typography>}
        {embed && type === "root" && <Typography variant="caption" color="text.secondary">Rebuilds the index for the whole library.</Typography>}
      </Stack>
    </DialogContent>
    <DialogActions>
      <Button onClick={onClose} disabled={locked}>Close</Button>
      {!scopeTool && <Button variant="contained" onClick={() => job.mutate()} disabled={(!method && !embed) || locked || Boolean(selected?.reason)}>
        {locked ? "Queueing…" : "Queue processing"}
      </Button>}
    </DialogActions>
  </Dialog>;
}
