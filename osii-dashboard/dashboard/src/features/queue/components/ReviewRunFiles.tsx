import { useState } from "react";
import { Alert, Button } from "@mui/material";
import { useNavigate } from "react-router-dom";

import type { RunFile } from "../../../domain/processingRun";
import { stageRunFiles } from "../intakeSelection";

export function ReviewRunFiles({ items }: { items: RunFile[] }) {
  const navigate = useNavigate();
  const [error, setError] = useState("");
  if (!items.some(item => item.path)) return null;
  return <>
    <Button size="small" variant="outlined" onClick={() => {
      try {
        stageRunFiles(items);
        navigate("/intake/advanced");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not save the intake selection.");
      }
    }}>Review files for a new run</Button>
    {error && <Alert severity="error">{error}</Alert>}
  </>;
}
