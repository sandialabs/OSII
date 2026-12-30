// src/api/scopes.ts
import { apiJson } from "./client";
import type {
  CollectionScopeListResponse,
  FolderScopeListResponse,
  ScopeArtifactsRequest,
  ScopeArtifactsResponse,
  ScopeDescribeRequest,
  ScopeMembersResponse,
  ScopeSummariesRequest,
  ScopeSummariesResponse,
  ScopeOverview,
} from "./types";

export async function getRootScope(): Promise<ScopeMembersResponse> {
  return apiJson<ScopeMembersResponse>("/api/scopes/root");
}

export async function listFolderScopes(): Promise<FolderScopeListResponse> {
  return apiJson<FolderScopeListResponse>("/api/scopes/folders");
}

export async function listCollectionScopes(): Promise<CollectionScopeListResponse> {
  return apiJson<CollectionScopeListResponse>("/api/scopes/collections");
}

export async function describeScope(
  scope: ScopeDescribeRequest,
): Promise<ScopeMembersResponse> {
  return apiJson<ScopeMembersResponse>("/api/scopes/describe", {
    method: "POST",
    json: scope,
  });
}

export async function getScopeSummaries(
  request: ScopeSummariesRequest,
): Promise<ScopeSummariesResponse> {
  return apiJson<ScopeSummariesResponse>("/api/scopes/summaries", {
    method: "POST",
    json: request,
  });
}

export async function getScopeOverview(scope: ScopeDescribeRequest): Promise<ScopeOverview> {
  return apiJson<ScopeOverview>("/api/scopes/overview", { method: "POST", json: { scope } });
}

export async function getScopeArtifacts(
  request: ScopeArtifactsRequest,
): Promise<ScopeArtifactsResponse> {
  return apiJson<ScopeArtifactsResponse>("/api/scopes/artifacts", {
    method: "POST",
    json: request,
  });
}

export type ReviewItem = {
  file_id: string; source_relpath: string; value: string;
  kind: "ai" | "edited" | "file" | "unknown"; processor: string | null;
  model: string | null; evidence: string | null; qualifier: string | null;
  reviewed: boolean; revision: string | null;
};

export const reviewMetadata = (params: URLSearchParams) => apiJson<{
  items: ReviewItem[]; total: number; limit: number; previous_models: Record<string, number>;
  models: { id: string; label: string }[]; default_chat?: string;
}>("/api/scopes/metadata-review?" + params);

export const queueMetadata = (field: string, model: string, selected: Record<string, string>) =>
  apiJson<{ queued: { file_id: string; run_id: string }[]; failed: { file_id: string; error: string }[] }>(
    "/api/scopes/metadata-review/queue", { method: "POST", json: { field, model, selected } });
