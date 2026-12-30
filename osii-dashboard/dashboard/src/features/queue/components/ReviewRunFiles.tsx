import { useState } from "react";
import { Alert, Button } from "@mui/material";
import { useNavigate } from "react-router-dom";

import { getProcessingRun, getRunReview } from "../../../api/queue";
import { runFilesForNewQueue, type RunFile } from "../../../domain/processingRun";
import { stageRunFiles } from "../intakeSelection";

export function ReviewRunFiles(props: { items: RunFile[] } | { runId: string; bounded?: boolean }) {
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if ("items" in props && !props.items.some(item => item.path)) return null;
  return <>
    <Button size="small" disabled={busy} onClick={async () => {
      setBusy(true);
      try {
        const items = "items" in props ? props.items : props.bounded
          ? (await getRunReview(props.runId)).items ?? [] : runFilesForNewQueue(await getProcessingRun(props.runId));
        if (!items.length) throw new Error("No failed files remain in this run.");
        stageRunFiles(items);
        navigate("/intake/advanced");
      } catch (cause) {
        setBusy(false);
        setError(cause instanceof Error ? cause.message : "Could not save the intake selection.");
      }
    }}>Review files for a new run</Button>
    {error && <Alert severity="error">{error}</Alert>}
  </>;
}
