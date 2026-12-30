import { useState } from "react";
import {
  Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, LinearProgress, Radio, RadioGroup, Stack, Typography,
} from "@mui/material";
import { useMutation } from "@tanstack/react-query";
import { queueObjectExtraction } from "../../../api/objects";
import { runCollectionSynthesis, runObjectSynthesis } from "../../../api/jobs";
import { createProcessingRun, queueSavedFileEmbeddings } from "../../../api/queue";
import type { ScopeDescribeRequest } from "../../../api/types";
import { ScopePicker } from "../../../components/discovery/ScopePicker";
import { sourceExtension } from "../../../domain/fileCompatibility";
import { actionLabels } from "../../../domain/processorActions";
import { ToolActionPanel } from "../../files/components/ToolActionPanel";
import { hasQueueScope, QueueActionMap, useQueueActions, type QueueChoice, type QueueTarget } from "./QueueActionMap";

export function QueueActionDialog({ target, initialChoice, onClose, onQueued }: {
  target: QueueTarget | null;
  initialChoice?: QueueChoice;
  onClose: () => void;
  onQueued: (runId: string) => void;
}) {
  const [scope, setScope] = useState<ScopeDescribeRequest | null>(target ? target.scope : { scope_type: "object", file_id: "" });
  const [filename, setFilename] = useState(target?.name);
  const [processorId, setProcessorId] = useState("");
  const [task, setTask] = useState(initialChoice);
  const { actions, catalog, document, kind: type } = useQueueActions(target ?? { scope, path: null, name: filename ?? "" });
  const selected = actions.find(option => option.stage === task?.stage);
  const methods = selected?.choices.find(option => option.action === task?.action)?.methods ?? [];
  const embed = task?.stage === "embedding" && !selected?.reason;
  const method = methods.find(item => item.id === processorId) ?? (methods.length === 1 ? methods[0] : undefined);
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
  const chooseScope = (next: ScopeDescribeRequest, item?: { label: string }) => {
    setScope(next);
    setFilename(item?.label);
    setTask(undefined);
    setProcessorId("");
    job.reset();
  };
  const locked = job.isPending;
  return <Dialog open onClose={locked ? undefined : onClose} fullWidth maxWidth="sm">
    <DialogTitle>{initialChoice ? actionLabels[initialChoice.action] : "New run"}</DialogTitle>
    <DialogContent>
      <Stack spacing={1.5} sx={{ pt: 1 }}>
        {target ? <Typography variant="subtitle2" sx={{ overflowWrap: "anywhere" }}>{target.name}</Typography>
          : scope && <ScopePicker value={scope} onChange={chooseScope} disabled={locked} stacked />}
        {catalog.isPending && <LinearProgress aria-label="Loading actions" />}
        {(catalog.error || job.error) && <Alert severity="error">{(catalog.error || job.error)?.message}</Alert>}
        {!initialChoice && hasQueueScope(scope) && <QueueActionMap actions={actions} value={task} disabled={locked}
          onChoose={next => { setTask(next); setProcessorId(""); job.reset(); }} />}
        {selected?.reason && <Typography variant="body2" color="text.secondary">{selected.reason}</Typography>}
        {!selected?.reason && methods.length > 1 && <RadioGroup aria-label="Processor" value={processorId}
          onChange={event => { setProcessorId(event.target.value); job.reset(); }}>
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
