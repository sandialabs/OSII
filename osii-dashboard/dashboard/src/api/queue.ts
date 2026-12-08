import { apiJson, buildApiUrl } from "./client";
import type {
  IntakeResolveResponse,
  IntakeReadiness,
  ProcessingRun,
  ProcessingRunsResponse,
  ProcessorEndpoint,
  ModelProvider,
  ModelProviderHealth,
  ModelPullJob,
  OllamaRecommendation,
  ManagedCapabilityService,
  SetupSummary,
  ExtractorRoute,
  ExtractorRoutesResponse,
  ExtractorRoutesSaveResponse,
  QueueBrowseResponse,
  SourceRescanResponse,
  UploadResponse,
  ScopeDescribeRequest,
} from "./types";

export async function browseIntake(
  path?: string,
  includePatterns = "",
  excludePatterns = "",
  showHidden = false,
): Promise<QueueBrowseResponse> {
  const params = new URLSearchParams();
  if (path) params.set("path", path);
  if (includePatterns) params.set("include_patterns", includePatterns);
  if (excludePatterns) params.set("exclude_patterns", excludePatterns);
  if (showHidden) params.set("show_hidden", "true");
  const suffix = params.toString() ? `?${params.toString()}` : "";
  return apiJson<QueueBrowseResponse>(`/api/browse${suffix}`);
}

export async function uploadQueueFiles(files: File[]): Promise<UploadResponse> {
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  const response = await fetch(buildApiUrl("/api/uploads"), { method: "POST", body: form });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail ?? "Upload failed");
  return data as UploadResponse;
}

export async function createProcessingRun(payload: Record<string, unknown>): Promise<ProcessingRun> {
  return apiJson<ProcessingRun>("/api/runs", { method: "POST", json: payload });
}

export function queueSearchIndex(options: { chunk_size: number; chunk_overlap: number }) {
  return apiJson<{ run_id: string }>("/api/embeddings/build", { method: "POST", json: options });
}

export function queueSavedFileEmbeddings(fileIds?: string[]) {
  return apiJson<{ run_id: string }>("/api/embeddings/build", {
    method: "POST", json: fileIds ? { file_ids: fileIds } : {},
  });
}

export async function resolveIntake(payload: Record<string, unknown>, signal?: AbortSignal): Promise<IntakeResolveResponse> {
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  if (signal?.aborted) abort();
  signal?.addEventListener("abort", abort, { once: true });
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, 30_000);
  try {
    return await apiJson<IntakeResolveResponse>("/api/resolve", { method: "POST", json: payload, signal: controller.signal });
  } catch (error) {
    if (timedOut) throw new Error("File selection took longer than 30 seconds. Retry, narrow the folder, or use File inventory for resumable metadata discovery.");
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", abort);
  }
}

export async function getIntakeReadiness(): Promise<IntakeReadiness> {
  return apiJson<IntakeReadiness>("/api/intake/readiness");
}

export async function rescanSourcePaths(apply = false): Promise<SourceRescanResponse> {
  return apiJson<SourceRescanResponse>("/api/intake/rescan-sources", {
    method: "POST",
    json: { apply },
  });
}

export async function getProcessorSettings(): Promise<{ settings: Record<string, Record<string, unknown>> }> {
  return apiJson("/api/admin/processor-settings");
}

export async function saveProcessorSettings(processorName: string, config: Record<string, unknown>) {
  return apiJson<{ processor_name: string; config: Record<string, unknown> }>(
    `/api/admin/processor-settings/${encodeURIComponent(processorName)}`,
    { method: "PUT", json: { config } },
  );
}

export async function listProcessingRuns(): Promise<ProcessingRunsResponse> {
  return apiJson("/api/runs");
}

export const queueStages = ["extraction", "synthesis", "enrichment", "embedding"] as const;
export type QueueStage = typeof queueStages[number];
export type QueueControl = Parameters<typeof controlProcessingRun>[1];
export type QueueRow = {
  id: string;
  run_id: string;
  run_status: string;
  kind: ScopeDescribeRequest["scope_type"];
  scope: ScopeDescribeRequest | null;
  target: string;
  location: string | null;
  path: string | null;
  tool: string;
  tool_id: string | null;
  status: string;
  updated_at: string;
  stages: Partial<Record<QueueStage, { status: string; processor: string | null }>>;
  controls: QueueControl[];
};

export type QueueFilters = {
  query: string;
  kind: "all" | QueueRow["kind"];
  disposition: "all" | "active" | "paused" | "failed" | "completed" | "cancelled";
  sort: QueueStage | "priority" | "target" | "tool" | "status" | "updated";
  descending: boolean;
  offset: number;
  limit: number;
};

export function listQueueRows(filters: QueueFilters, signal?: AbortSignal) {
  const params = new URLSearchParams(Object.entries(filters).map(([key, value]) => [key, String(value)]));
  return apiJson<{ rows: QueueRow[]; total: number; active_runs: number; busy_runs: number; worker: ProcessingRunsResponse["worker"] }>(
    `/api/queue?${params}`, { signal },
  );
}

export async function recoverProcessingQueue(): Promise<{
  recovered_run_ids: string[];
  recovered_count: number;
  worker: ProcessingRunsResponse["worker"];
}> {
  return apiJson("/api/runs/recover", { method: "POST", json: {} });
}

export function getProcessingRun(runId: string, signal?: AbortSignal): Promise<ProcessingRun> {
  return apiJson(`/api/runs/${encodeURIComponent(runId)}`, { signal });
}

export async function getProcessingRunLogs(runId: string, signal?: AbortSignal): Promise<{ run_id: string; logs: string[] }> {
  return apiJson(`/api/runs/${encodeURIComponent(runId)}/logs`, { signal });
}

export function getRunSources(runId: string, cursor: number, signal?: AbortSignal) {
  return apiJson<{ items: { file_id: string; filename: string; source_relpath?: string; has_text: boolean }[]; next_cursor: number | null }>(
    `/api/enrichment-jobs/runs/${encodeURIComponent(runId)}/sources?limit=25&cursor=${cursor}`, { signal },
  );
}

export async function controlProcessingRun(
  runId: string,
  action: "pause" | "resume" | "cancel" | "retry" | "retry-embeddings" | "retry-reading" | "retry-synthesis" | "retry-enrichment",
): Promise<{ run_id: string; status: string; queue_status: string }> {
  return apiJson(`/api/runs/${encodeURIComponent(runId)}/${action}`, {
    method: "POST",
    json: {},
  });
}

export async function listProcessorEndpoints(): Promise<{ processors: ProcessorEndpoint[] }> {
  return apiJson("/api/admin/processors");
}

export async function createProcessorEndpoint(payload: { base_url: string; id?: string; model_connection?: string }) {
  return apiJson<{ processor: ProcessorEndpoint }>("/api/admin/processors", { method: "POST", json: payload });
}

export async function deleteProcessorEndpoint(id: string) {
  return apiJson<{ deleted: string }>(`/api/admin/processors/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function updateProcessorEndpoint(id: string, payload: {
  model_connection?: string;
  model_access?: ProcessorEndpoint["model_access"];
  base_url?: string;
  enabled?: boolean;
  preserve_processor?: boolean;
}) {
  return apiJson<{ processor: ProcessorEndpoint }>(`/api/admin/processors/${encodeURIComponent(id)}`, { method: "PUT", json: payload });
}

export async function checkProcessorEndpoint(id: string, test = false) {
  return apiJson<{ ok: boolean; status: number | null; detail: string }>(
    `/api/admin/processors/${encodeURIComponent(id)}/${test ? "test" : "health"}`,
    { method: "POST", json: {} },
  );
}

export async function listModelProviders(): Promise<{ providers: ModelProvider[]; ollama_recommendations: OllamaRecommendation[] }> {
  return apiJson("/api/admin/model-providers");
}

export async function createModelProvider(payload: ModelProvider) {
  return apiJson<{ provider: ModelProvider }>(`/api/admin/model-providers/${encodeURIComponent(payload.id)}`, { method: "PUT", json: payload });
}

export async function deleteModelProvider(id: string) {
  return apiJson<{ deleted: string }>(`/api/admin/model-providers/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function checkModelProvider(id: string) {
  return apiJson<ModelProviderHealth>(
    `/api/admin/model-providers/${encodeURIComponent(id)}/health`,
    { method: "POST", json: {} },
  );
}

export async function saveModelProviderCredential(id: string, apiKey: string) {
  return apiJson<{ provider_id: string; credential_present: boolean; credential_source: string }>(
    `/api/admin/model-providers/${encodeURIComponent(id)}/credential`,
    { method: "PUT", json: { api_key: apiKey } },
  );
}

export async function deleteModelProviderCredential(id: string) {
  return apiJson<{ provider_id: string; credential_present: boolean }>(
    `/api/admin/model-providers/${encodeURIComponent(id)}/credential`,
    { method: "DELETE" },
  );
}

export async function getSetupSummary(): Promise<SetupSummary> {
  return apiJson<SetupSummary>("/api/admin/setup");
}

export async function getExtractorRoutes(): Promise<ExtractorRoutesResponse> {
  return apiJson("/api/extractor-routes");
}

export async function saveExtractorRoutes(routes: ExtractorRoute[]): Promise<ExtractorRoutesSaveResponse> {
  return apiJson("/api/extractor-routes", {
    method: "PUT",
    json: { routes },
  });
}

export async function controlCapabilityService(
  id: string,
  action: "start" | "stop" | "restart",
): Promise<ManagedCapabilityService> {
  return apiJson(`/api/admin/services/${encodeURIComponent(id)}/${action}`, {
    method: "POST",
    json: {},
  });
}

export async function getCapabilityServiceLogs(id: string): Promise<{ service_id: string; lines: string[] }> {
  return apiJson(`/api/admin/services/${encodeURIComponent(id)}/logs`);
}

export async function pullOllamaModel(id: string, model: string): Promise<ModelPullJob> {
  return apiJson<ModelPullJob>(`/api/admin/model-providers/${encodeURIComponent(id)}/models/pull`, {
    method: "POST",
    json: { model },
  });
}

export async function getOllamaPullStatus(id: string, jobId: string): Promise<ModelPullJob> {
  return apiJson<ModelPullJob>(`/api/admin/model-providers/${encodeURIComponent(id)}/models/pull/${encodeURIComponent(jobId)}`);
}
