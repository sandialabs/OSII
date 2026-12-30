import type { ProcessorOperation, ToolMethod } from "../api/tools";
import type { CapabilityReadiness } from "../api/types";

export type ProcessorKind = NonNullable<CapabilityReadiness["kind"]>;

export const processorGroups: Record<ProcessorKind, string> = {
  extractor: "Extractors",
  synthesizer: "Synthesizers",
  enricher: "Enrichers",
  embedder: "Embedders",
};

// The API contract groups services. The catalog action names what a user can do.
export type ProcessorAction = ProcessorOperation | "summary.write" | "wiki.write";
export const actionLabels: Record<ProcessorAction, string> = {
  extraction: "Read text",
  enrichment: "Enrich",
  analysis: "Analyze",
  synthesis: "Write from sources",
  "summary.write": "Summarize",
  "wiki.write": "Create wiki",
  embedding: "Build embeddings",
};

export function processorAction(operation: ProcessorOperation, action?: string): ProcessorAction {
  return action === "wiki.write" || action === "summary.write" ? action : operation;
}

export function groupProcessorActions(operation: ProcessorOperation, methods: ToolMethod[]) {
  const groups = new Map<ProcessorAction, ToolMethod[]>();
  for (const method of methods) {
    const action = processorAction(operation, method.action);
    const group = groups.get(action);
    if (group) group.push(method);
    else groups.set(action, [method]);
  }
  // Keep the usual disabled controls when no compatible method is connected.
  if (!groups.size) groups.set(operation === "synthesis" ? "summary.write" : operation, []);
  return Array.from(groups, ([action, methods]) => ({ action, methods }));
}

export function methodLabel(kind: ProcessorKind, item?: CapabilityReadiness) {
  if (kind === "enricher" && !item?.descriptor && !item?.action) return "Method";
  const fallback = { extractor: "extraction", synthesizer: "synthesis", enricher: "enrichment", embedder: "embedding" } as const;
  const action = item?.action ?? (kind === "synthesizer" ? "summary.write" : undefined);
  return actionLabels[processorAction(item?.descriptor?.operation ?? fallback[kind], action)];
}

export function acceptsFileText(item: CapabilityReadiness) {
  const scopes = item.descriptor?.capabilities?.scope_types;
  return !item.descriptor?.input_product && (!scopes?.length || scopes.includes("object"));
}
