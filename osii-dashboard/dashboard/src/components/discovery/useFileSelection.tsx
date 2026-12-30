import { useWorkbenchHome } from "../../hooks/useWorkbenchHome";
import { useState } from "react";
import { Button } from "@mui/material";
import { ProcessingOptions } from "./ProcessingOptions";
import { AskSources } from "./AskSources";

export type FileChoice = { selectedIds: ReadonlySet<string>; onToggle?: (id: string) => void };

export function useFileSelection() {
  const home = useWorkbenchHome();
  const [ids, setIds] = useState<Set<string> | null>(null);
  function toggle(id: string) {
    setIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }
  const choice: FileChoice = { selectedIds: ids ?? new Set<string>(), onToggle: ids ? toggle : undefined };
  const controls = home.data?.document_qa === false ? null : ids ? <>
    {!!ids.size && <ProcessingOptions label={ids.size.toLocaleString() + " selected files"} fileIds={[...ids]} />}
    {!!ids.size && <AskSources fileIds={[...ids]} label={ids.size === 1 ? "Ask about this file" : "Ask about " + ids.size + " files"} />}
    <Button size="small" color="inherit" onClick={() => setIds(null)}>Cancel selection</Button>
  </> : <Button size="small" color="secondary" onClick={() => setIds(new Set())}>Select files</Button>;
  return { choice, controls, active: !!ids };
}
