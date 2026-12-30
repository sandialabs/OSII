import type { ProcessingRun } from "../api/types";

export type RunFile = NonNullable<ProcessingRun["items"]>[number];

export function runTitle(run: ProcessingRun): string {
  return run.processing_flow?.name || run.tool_label || (run.workflow === "tool" ? "Tool run" : "File processing");
}

export function failedRunFiles(run: ProcessingRun): RunFile[] {
  return (run.items ?? []).filter(item => item.error || item.status === "error" || item.status === "partial");
}

export function runHasFailures(run: ProcessingRun): boolean {
  return Boolean(run.error || run.indexing_error || run.status === "error" || run.indexing_status === "error"
    || failedRunFiles(run).length || Object.keys(run.indexing_progress?.failures ?? {}).length);
}

const statusLabels: Record<string, string> = {
  done: "Completed", error: "Failed", partial: "Completed with issues",
  metadata_only: "Added without text",
  pending: "Pending", staged: "Staged", queued: "Queued", running: "Running", skipped: "Skipped",
  pausing: "Pausing", paused: "Paused", cancelling: "Cancelling", cancelled: "Cancelled", reused: "Reused",
};

export function processingStatus(status: string): string {
  return statusLabels[status] ?? status;
}

export function runStatusLabel(run: ProcessingRun): string {
  if (run.scan?.files && run.status === "error") return "Incomplete";
  return run.status === "done" && runHasFailures(run) ? "Completed with issues" : processingStatus(run.status);
}

export function intakeStageCounts(run: ProcessingRun) {
  if (!["intake", "library"].includes(run.workflow ?? "") || !run.items?.length) return [];
  const count = (stage: string) => run.items?.filter(item => ["done", "reused"].includes(item.steps?.[stage] ?? "")).length ?? 0;
  const total = run.total ?? run.items.length;
  const groups = [
    { label: "Readable", completed: count("source") },
    { label: "Text saved", completed: run.items.filter(item => item.text_ready ?? Boolean(item.extraction_variant_id)).length },
  ];
  if (run.operations?.synthesize) groups.push({ label: "Summarized", completed: count("synthesizer") });
  if (run.operations?.enrich) groups.push({ label: enricherLabels(run).done, completed: count("enricher") });
  if (run.operations?.embed) groups.push({ label: "Embedded", completed: run.indexing_progress?.completed_documents ?? run.indexing_file_ids?.length ?? 0 });
  return groups.map(group => ({ ...group, total }));
}

export function enricherLabels(run: ProcessingRun) {
  if (run.enricher_action === "wiki.write") return { action: "Create wiki", done: "Wikis created", retry: "Retry wiki creation" };
  if (run.enricher_operation === "synthesis") return { action: "Write from sources", done: "Written", retry: "Retry writing" };
  if (run.enricher_operation === "analysis") return { action: "Analyze", done: "Analyzed", retry: "Retry analysis" };
  return { action: "Enrich", done: "Enriched", retry: "Retry enrichment" };
}

export function runReport(run: ProcessingRun, logs = run.logs) {
  return {
    run_id: run.id, queue_job_id: run.queue_job_id, status: run.status, control_state: run.control_state,
    workflow: run.workflow, scan: run.scan, operation: run.operation, enricher_operation: run.enricher_operation, enricher_action: run.enricher_action, tool: run.tool_id, title: runTitle(run), scope: run.scope, collection_id: run.collection_id,
    created_at: run.created_at, started_at: run.started_at, finished_at: run.finished_at,
    processing_flow: run.processing_flow, selection: run.selection, operations: run.operations,
    models: run.model_targets, analysis_model: (run as ProcessingRun & { study_result?: { model?: string } }).study_result?.model,
    embedding: run.embedding_target, embedding_model: run.embedding_model,
    indexing_file_ids: run.indexing_file_ids, indexing_status: run.indexing_status, indexing_progress: run.indexing_progress,
    error: run.error, error_phase: run.error_phase, indexing_error: run.indexing_error,
    input_summary: run.input_summary, batch_progress: run.batch_progress, diagnostics: run.diagnostics, items: run.items, logs,
  };
}

export function recordedFileStages(run: ProcessingRun, item: RunFile, indexingFiles: ReadonlySet<string>) {
  const diagnostics = item.error ? item.diagnostics ?? [] : [];
  const extractionFailed = item.extract_error || (item.status === "error" && diagnostics.some(record => record.phase === "extraction"));
  const steps: Record<string, string | undefined> = item.steps ?? {
    extraction: extractionFailed ? "error" : item.extraction_variant_id ? "done" : undefined,
    synthesizer: item.synthesis_error ? "error" : item.synthesis ? "done" : undefined,
    enricher: item.enrichment_error ? "error" : item.enrichment ? "done" : undefined,
  };
  const indexFailure = item.file_id ? run.indexing_progress?.failures?.[item.file_id] : undefined;
  const noText = item.status === "metadata_only" || (item.status === "error" && item.text_ready !== true && !item.extraction_variant_id);
  const embedding = indexFailure ? "error" : item.file_id && (
    run.indexing_progress?.running_file_ids?.includes(item.file_id) ? "running"
      : run.indexing_progress?.completed_file_ids?.includes(item.file_id)
        || (run.indexing_status === "done" && indexingFiles.has(item.file_id)) ? "done"
        : item.text_ready && run.operations?.embed ? "queued" : undefined
  );
  const stages = [
    { label: "Check source", processor: "Core file reader", status: steps.source === "error" ? "error" : undefined },
    { label: "Read text", processor: item.extractor, status: steps.extraction },
    { label: "Summarize", processor: item.synthesizer, status: steps.synthesizer ?? (noText && run.operations?.synthesize ? "skipped" : undefined) },
    { label: enricherLabels(run).action, processor: item.enricher, status: steps.enricher ?? (noText && run.operations?.enrich ? "skipped" : undefined) },
    { label: "Embed", processor: item.embedder ?? run.embedding_target?.provider, status: steps.embedding ?? embedding ?? (noText && run.operations?.embed ? "skipped" : undefined) },
  ];
  return stages.flatMap(({ label, processor, status }) => status ? [{ label, processor, status }] : []);
}

export function filesNeedingAttention(runs: ProcessingRun[]): RunFile[] {
  const ordered = [...runs].sort((a, b) => a.created_at.localeCompare(b.created_at));
  const files = new Map<string, { item: RunFile; failures: Set<string> }>();
  const pathsById = new Map<string, string>();
  for (const run of ordered) {
    for (const item of run.items ?? []) {
      if (item.file_id && item.path) pathsById.set(item.file_id, item.path);
    }
  }
  for (const run of ordered) {
    const indexed = new Set(run.indexing_file_ids);
    for (const item of run.items ?? []) {
      const path = item.path || pathsById.get(item.file_id ?? "");
      const key = path || item.file_id;
      if (!key) continue;
      const state = files.get(key) ?? { item: { ...item, path }, failures: new Set<string>() };
      if (path) state.item = { ...item, path };
      const stages = recordedFileStages(run, item, indexed);
      for (const stage of stages) {
        if (["error", "partial"].includes(stage.status)) state.failures.add(stage.label);
        if (["done", "reused"].includes(stage.status)) state.failures.delete(stage.label);
      }
      if (stages.some(stage => ["error", "partial"].includes(stage.status))) {
        state.failures.delete("File processing");
      } else if (item.status === "done" || item.status === "metadata_only") {
        state.failures.delete("File processing");
      } else if (item.status === "error" || item.status === "partial"
        || (run.status === "error" && ["pending", "queued", "running"].includes(item.status))) {
        state.failures.add("File processing");
      }
      if (item.steps?.source === "done") state.failures.delete("Check source");
      files.set(key, state);
    }
  }
  return [...files.values()].filter(state => state.failures.size).map(state => state.item);
}

export function runFilesForNewQueue(run: ProcessingRun): RunFile[] {
  const failed = new Set(failedRunFiles(run));
  return (run.items ?? []).filter(item => item.path && (
    failed.has(item)
    || (item.file_id && run.indexing_progress?.failures[item.file_id])
    || (run.status === "error" && ["pending", "queued", "running"].includes(item.status))
  ));
}
