import { useWorkbenchHome } from "../../hooks/useWorkbenchHome";
import { Alert, Button, Stack } from "@mui/material";
import QuestionAnswerOutlined from "@mui/icons-material/QuestionAnswerOutlined";
import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { apiJson } from "../../api/client";
import type { ScopeDescribeRequest } from "../../api/types";
import { askPath, fileSelection, scopeKey, type SourceKey } from "./sources";

type Target = { runId: string } | { scope: ScopeDescribeRequest } | { scan: string } | { fileIds: string[] } | { folderPath: string };
export function AskSources({ label, ...target }: Target & { label: string }) {
  const navigate = useNavigate();
  const home = useWorkbenchHome();
  const open = useMutation({
    mutationFn: async (): Promise<SourceKey> => {
      if ("runId" in target) {
        // The diagnostics page holds a single page of files. Resolve the
        // complete selection only on the explicit handoff to Document Q&A.
        const { getProcessingRun } = await import("../../api/queue");
        const run = await getProcessingRun(target.runId);
        return fileSelection((run.items ?? []).flatMap(item => item.file_id ? [item.file_id] : []));
      }
      if ("fileIds" in target) return fileSelection(target.fileIds);
      if ("folderPath" in target) {
        const folder = await apiJson<{ folder_id: string } | { selection: string }>("/api/scopes/sources/folder?" +
          new URLSearchParams({ path: target.folderPath }), { method: "POST" });
        return "folder_id" in folder ? { kind: "folder", id: folder.folder_id } : { kind: "selection", id: folder.selection };
      }
      throw new Error("Choose a source.");
    },
    onSuccess: source => navigate(askPath(source)),
  });
  if (home.data?.document_qa === false) return null;
  const direct = "scope" in target ? scopeKey(target.scope) : "scan" in target ? { kind: "scan" as const, id: target.scan } : null;
  const props = { size: "small", color: "secondary", startIcon: <QuestionAnswerOutlined fontSize="small" />,
    sx: { textTransform: "none", flexShrink: 0 } } as const;
  if (direct) return direct.id ? <Button {...props} component={Link} to={askPath(direct)}>{label}</Button> : null;
  return <Stack alignItems="start">
    <Button {...props} disabled={open.isPending || ("fileIds" in target && !target.fileIds.length)}
      onClick={() => open.mutate()}>{open.isPending ? "Opening…" : label}</Button>
    {open.error && <Alert severity="error" onClose={open.reset}>{open.error.message}</Alert>}
  </Stack>;
}
