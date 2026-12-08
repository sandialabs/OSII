import { Button, Stack, Tooltip } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { getObjectSummaries } from "../../../api/objects";
import { queueStages, type QueueStage } from "../../../api/queue";
import { getToolCatalog, type ToolMethod } from "../../../api/tools";
import type { ScopeDescribeRequest, ScopeType } from "../../../api/types";
import { sourceCompatibility } from "../../../domain/fileCompatibility";

export type QueueTarget = { scope: ScopeDescribeRequest | null; path: string | null; name: string; kind?: ScopeType };
export const actionLabels: Record<QueueStage, string> = {
  extraction: "Read text",
  synthesis: "Summarize",
  enrichment: "Enrich",
  embedding: "Build embeddings",
};
const actionHelp: Record<QueueStage, string> = {
  extraction: "Read the original. For a saved file, keep the current text and save another version.",
  synthesis: "Create a summary from saved text.",
  enrichment: "Choose a tool such as metadata suggestions or wiki generation.",
  embedding: "Index saved text for semantic search.",
};

export function hasQueueScope(scope: ScopeDescribeRequest | null) {
  if (!scope) return false;
  if (scope.scope_type === "root") return true;
  if (scope.scope_type === "object") return Boolean(scope.file_id);
  return Boolean(scope.scope_type === "folder" ? scope.folder_id : scope.collection_id);
}

export function useQueueActions(target: QueueTarget, busy = false) {
  const catalog = useQuery({ queryKey: ["tool-catalog"], queryFn: getToolCatalog, staleTime: 30_000 });
  const scope = target.scope;
  const type = scope?.scope_type ?? target.kind ?? "object";
  const id = scope?.scope_type === "object" ? scope.file_id : "";
  const summary = useQuery({
    queryKey: ["processing-runs", "action-document", id],
    queryFn: async () => (await getObjectSummaries({ file_ids: [id] })).summaries[0] ?? null,
    enabled: Boolean(id),
    staleTime: 15_000,
  });
  const document = summary.data;
  const methods: Record<QueueStage, ToolMethod[]> = { extraction: [], synthesis: [], enrichment: [], embedding: [] };
  const ready = hasQueueScope(scope);
  for (const method of catalog.data?.methods ?? []) {
    if (!method.scopes.includes(type)) continue;
    if (method.execution === "scope" && ready) methods.enrichment.push(method);
    else if (method.action === "summary.write" && ready && (type === "object" || type === "collection")) methods.synthesis.push(method);
    else if (method.action === "text.read" && type === "object" &&
      sourceCompatibility({ filename: document?.filename ?? target.name, mime: document?.mime }, method.source_types ?? {}) === "supported") {
      methods.extraction.push(method);
    }
  }
  const unavailable = busy ? "This run is still active." : catalog.isPending ? "Loading processors."
    : catalog.isError ? "Processors could not be loaded." : catalog.data?.permissions?.run === false ? "Processing is unavailable for this account." : "";
  const textRequired = type === "object" && (!id || !document?.has_preferred_text)
    ? id && summary.isPending ? "Checking for saved text."
      : summary.isError ? "Could not check saved text." : "Read text first."
    : "";
  const prerequisites: Record<QueueStage, string> = {
    extraction: !target.path && !document ? id && summary.isPending ? "Checking the saved file." : "An original file is required." : "",
    synthesis: textRequired,
    enrichment: textRequired,
    embedding: type === "object" || type === "root" ? textRequired : "Choose a file or the library.",
  };
  return {
    kind: type, catalog, document,
    actions: queueStages.map(stage => ({
      stage, methods: methods[stage],
      reason: unavailable || prerequisites[stage] || (
        stage === "embedding" ? ready ? "" : "Choose a file or the library."
          : methods[stage].length ? "" : "No compatible processor for this scope."
      ),
    })),
  };
}

export function QueueActionMap({ actions, value, disabled = false, onChoose }: {
  actions: ReturnType<typeof useQueueActions>["actions"];
  value?: QueueStage;
  disabled?: boolean;
  onChoose: (stage: QueueStage) => void;
}) {
  return <Stack direction="row" gap={0.5} flexWrap="wrap" role="group" aria-label="Processing actions">
    {actions.map(({ stage, reason }) => <Tooltip key={stage} title={reason || actionHelp[stage]} describeChild disableInteractive>
      <Button size="small" color="secondary" variant={stage === value ? "contained" : "outlined"} aria-disabled={disabled || Boolean(reason)}
        aria-pressed={value === undefined ? undefined : stage === value}
        sx={{ height: 26, minWidth: 0, px: 0.75, fontSize: "0.76rem", textTransform: "none", whiteSpace: "nowrap",
          "&[aria-disabled=true]": { color: "text.disabled", borderColor: "divider" } }}
        onClick={() => { if (!disabled && !reason) onChoose(stage); }}>
        {actionLabels[stage]}
      </Button>
    </Tooltip>)}
  </Stack>;
}
