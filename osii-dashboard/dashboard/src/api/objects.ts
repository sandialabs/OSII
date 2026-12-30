// src/api/objects.ts
import { apiJson } from "./client";
import type {
  CanonicalSpanContextResponse,
  CanonicalSpanResponse,
  ObjectAggregate,
  ObjectManifestResponse,
  ObjectSummariesRequest,
  ObjectSummariesResponse,
  ObjectSynthesesResponse,
  ObjectTextsResponse,
  PreferredTextResponse,
  ExtractionVariantsResponse,
  ExtractionArtifactsResponse,
  ProcessingRun,
} from "./types";

export async function getObject(fileId: string): Promise<ObjectAggregate> {
  return apiJson<ObjectAggregate>(`/api/objects/${encodeURIComponent(fileId)}`);
}

export function findCatalogFiles(text: string, signal?: AbortSignal, cursor?: string) {
  const params = new URLSearchParams({ limit: "100", text });
  if (cursor) params.set("cursor", cursor);
  return apiJson<{
    items: { file_id: string; filename: string; source_relpath: string; mime: string | null }[];
    next_cursor: string | null;
  }>(`/api/catalog/files?${params}`, { signal });
}

export async function getObjectSummaries(
  request: ObjectSummariesRequest,
): Promise<ObjectSummariesResponse> {
  return apiJson<ObjectSummariesResponse>("/api/objects/summaries", {
    method: "POST",
    json: request,
  });
}

export async function getObjectManifest(
  fileId: string,
): Promise<ObjectManifestResponse> {
  return apiJson<ObjectManifestResponse>(
    `/api/objects/${encodeURIComponent(fileId)}/manifest`,
  );
}

export async function getObjectTexts(fileId: string): Promise<ObjectTextsResponse> {
  return apiJson<ObjectTextsResponse>(
    `/api/objects/${encodeURIComponent(fileId)}/texts`,
  );
}

export async function getObjectExtractions(fileId: string, includeArtifacts = false): Promise<ExtractionVariantsResponse> {
  return apiJson<ExtractionVariantsResponse>(
    `/api/objects/${encodeURIComponent(fileId)}/extractions${includeArtifacts ? "?include_artifacts=true" : ""}`,
  );
}

export async function getObjectExtractionArtifacts(
  fileId: string,
  variantId: string,
): Promise<ExtractionArtifactsResponse> {
  return apiJson<ExtractionArtifactsResponse>(
    `/api/objects/${encodeURIComponent(fileId)}/extractions/${encodeURIComponent(variantId)}/artifacts`,
  );
}

export type ExtractionJob = {
  extractor_name: string;
  extraction_policy: "make_primary" | "save_variant";
  pdf_ocr_mode?: "missing_text" | "all_pages";
};

export async function queueObjectExtraction(fileId: string, payload: ExtractionJob): Promise<ProcessingRun> {
  return apiJson<ProcessingRun>(
    `/api/objects/${encodeURIComponent(fileId)}/extractions`,
    { method: "POST", json: payload },
  );
}

export async function makeObjectExtractionPrimary(fileId: string, variantId: string): Promise<ExtractionVariantsResponse> {
  return apiJson<ExtractionVariantsResponse>(
    `/api/objects/${encodeURIComponent(fileId)}/extractions/${encodeURIComponent(variantId)}/primary`,
    { method: "POST", json: {} },
  );
}

export async function getPreferredObjectText(
  fileId: string,
): Promise<PreferredTextResponse> {
  return apiJson<PreferredTextResponse>(
    `/api/objects/${encodeURIComponent(fileId)}/texts/preferred`,
  );
}

export async function getObjectSyntheses(
  fileId: string,
): Promise<ObjectSynthesesResponse> {
  return apiJson<ObjectSynthesesResponse>(
    `/api/objects/${encodeURIComponent(fileId)}/syntheses`,
  );
}

export async function getObjectTextSpan(params: {
  fileId: string;
  charStart: number;
  charEnd: number;
}): Promise<CanonicalSpanResponse> {
  const search = new URLSearchParams({
    char_start: String(params.charStart),
    char_end: String(params.charEnd),
  });

  return apiJson<CanonicalSpanResponse>(
    `/api/text/objects/${encodeURIComponent(params.fileId)}/span?${search.toString()}`,
  );
}

export async function getObjectTextSpanContext(params: {
  fileId: string;
  charStart: number;
  charEnd: number;
  contextChars?: number;
}): Promise<CanonicalSpanContextResponse> {
  const search = new URLSearchParams({
    char_start: String(params.charStart),
    char_end: String(params.charEnd),
  });

  if (params.contextChars !== undefined) {
    search.set("context_chars", String(params.contextChars));
  }

  return apiJson<CanonicalSpanContextResponse>(
    `/api/text/objects/${encodeURIComponent(params.fileId)}/span/context?${search.toString()}`,
  );
}

export async function getExtractionText(fileId: string, variantId: string) {
  return apiJson<{ file_id: string; extraction_id: string; text: string; segments: import("./types").ManifestRecord[] }>(`/api/objects/${encodeURIComponent(fileId)}/extractions/${encodeURIComponent(variantId)}/texts`);
}
