import type { IntakeReadiness, ScopeOverview } from "../api/types";

export type WorkflowStepId =
  | "source"
  | "extractor"
  | "embedding"
  | "language"
  | "text"
  | "index";
export type WorkflowStep = {
  id: WorkflowStepId;
  label: string;
  complete: boolean;
  detail: string;
  action: string;
};

export function activeEmbedder(readiness?: IntakeReadiness) {
  return readiness?.embedders.find(item =>
    item.id === readiness.defaults.embedder || item.aliases?.includes(readiness.defaults.embedder));
}

export function libraryWorkflowSteps(
  readiness?: IntakeReadiness,
  overview?: ScopeOverview,
  sourceReady?: boolean,
): WorkflowStep[] {
  const extractor = readiness?.extractors.find(
    (item) =>
      item.id === readiness.defaults.extractor ||
      item.aliases?.includes(readiness.defaults.extractor),
  );
  const embedding = activeEmbedder(readiness);
  const count = overview?.file_count ?? 0;
  const textCount = overview?.processing.text_count ?? 0;
  const indexedCount = overview?.processing.indexed_count ?? 0;
  return [
    {
      id: "source",
      label: "Choose source",
      complete: sourceReady ?? Boolean(readiness?.source?.ready_for_intake),
      detail:
        readiness?.source?.detail ||
        "Choose an accessible documents folder and a writable OSII data directory.",
      action: "Choose folder",
    },
    {
      id: "extractor",
      label: "Connect reader",
      complete: Boolean(extractor?.available),
      detail: extractor?.available
        ? `${extractor.display_name} is available. Intake also checks the rules for each file type.`
        : "Connect the selected extractor, or choose an available one in the extraction rules.",
      action: "Review extractors",
    },
    {
      id: "embedding",
      label: "Connect AI-powered search",
      complete: Boolean(
        embedding?.available &&
          !embedding.lexical &&
          embedding.id !== "local.hashing",
      ),
      detail:
        embedding?.detail ||
        "Select an embedding model and test it for AI-powered search.",
      action: "Set up AI-powered search",
    },
    {
      id: "language",
      label: "Connect chat",
      complete: Boolean(readiness?.language_model?.available),
      detail:
        readiness?.language_model?.detail ||
        "Choose a default language model for AI chat. Source excerpts are a no-AI fallback, not generated answers.",
      action: "Set up AI chat",
    },
    {
      id: "text",
      label: "Read documents",
      complete: count > 0 && textCount === count,
      detail: count
        ? `${textCount} of ${count} library documents have saved text. Review failed or empty extractions in Intake.`
        : "Choose files in Intake and run document reading. A connected model does not process files automatically.",
      action: "Read documents",
    },
    {
      id: "index",
      label: "Build index",
      complete:
        count > 0 &&
        indexedCount === count &&
        overview?.processing.semantic_index.status === "ready" &&
        (!embedding?.dimensions ||
          embedding.dimensions ===
            overview?.processing.semantic_index.dimensions),
      detail: count
        ? `${indexedCount} of ${count} library documents are ready for AI-powered search. Open Search index to build from saved text.`
        : "Build the search index once your library has saved text.",
      action: "Open search index",
    },
  ];
}

export function isActiveRun(status: string | undefined): boolean {
  return status !== undefined && ["queued", "pending", "running", "pausing", "cancelling"].includes(status);
}

/** Busy queues refresh promptly; empty and terminal queues stay quiet. */
export function queuePollInterval(runs?: readonly {status: string}[]): number {
  return runs?.some(run => isActiveRun(run.status)) ? 3000 : 30_000;
}
