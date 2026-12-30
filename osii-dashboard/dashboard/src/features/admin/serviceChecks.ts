import { apiJson } from "../../api/client";
import { checkModelProvider, checkProcessorEndpoint } from "../../api/queue";
import type { ToolMethod } from "../../api/tools";
import type { ProcessorEndpoint, SetupSummary } from "../../api/types";
import { sourceCompatibility } from "../../domain/fileCompatibility";
import { actionLabels, processorAction, type ProcessorKind } from "../../domain/processorActions";
import type { FlowTestAttempt } from "../../domain/processingFlowTests";
import { matchingEndpoint, processorDetailsPath } from "./processorDetails";

export const scopeNames: Record<string, string> = { object: "File", folder: "Folder", collection: "Collection", root: "Library" };
const setupPath = "/intake/advanced";
export type Check = {
  id: string; name: string; url: string; role: string; state: string; warning?: string; configure: string;
  connection?: { id: string; name: string; model: string };
  processorId?: string;
  models?: SetupSummary["processor_models"];
  kind?: ProcessorKind;
  scopes?: string[]; formats?: readonly string[]; sample?: string;
  test?: () => Promise<FlowTestAttempt>;
};

export function modelChecks(summary: SetupSummary): Check[] {
  const checks: Check[] = [];
  for (const provider of summary.providers) {
    const { id, chat_model, synthesis_model, embedding_model } = provider;
    const choices = [
      { role: chat_model === synthesis_model ? "Chat & writing" : "Chat", model: chat_model, capability: "chat" },
      { role: "Writing", model: synthesis_model !== chat_model ? synthesis_model : "", capability: "chat" },
      { role: "AI-powered search", model: embedding_model, capability: "embedding" },
    ].filter(item => item.model);
    if (!choices.length) choices.push({ role: "Connection", model: "", capability: "" });
    for (const { role, model, capability } of choices) checks.push({
      id: `model/${id}/${capability}/${model}`, name: [provider.display_name || id, model].filter(Boolean).join(" · "),
      connection: { id, name: provider.display_name || id, model },
      url: provider.base_url, role, configure: setupPath + "?provider=" + encodeURIComponent(id) + "#models",
      state: !provider.enabled ? "Disabled" : (capability === "embedding" ? provider.default_embedding :
        model && model === chat_model && provider.default_chat) ? "Default" : "Configured",
      test: () => model ? apiJson<FlowTestAttempt>(`/api/admin/model-providers/${encodeURIComponent(id)}/test-model`,
        { method: "POST", json: { capability, model } }) : checkModelProvider(id),
    });
  }
  return checks;
}

export function processorChecks(summary: SetupSummary, endpoints: ProcessorEndpoint[], methods: ToolMethod[], extension: string) {
  const checks: Check[] = [];
  const defaults = { extractor: "extraction", synthesizer: "synthesis", enricher: "enrichment", embedder: "embedding" } as const;
  for (const group of Object.keys(defaults) as ProcessorKind[]) {
    for (const item of summary.readiness[`${group}s`]) {
      if (["firstN", "recursive"].includes(item.id)) continue;
      const kind = item.kind ?? group;
      const endpoint = matchingEndpoint(item, endpoints);
      const method = methods.find(row => row.id === item.id);
      const operation = method?.operation ?? item.descriptor?.operation ?? defaults[kind];
      const action = method?.action ?? item.action ?? (kind === "synthesizer" ? "summary.write" : undefined);
      const types = method?.source_types ?? item.descriptor?.capabilities ?? item.capabilities;
      const scopes = method?.scopes ?? item.descriptor?.capabilities?.scope_types ?? endpoint?.capabilities?.scope_types;
      const warning = method?.configuration_error || endpoint?.model_error || (!item.available && item.detail) || undefined;
      const assignments = summary.processor_models?.assignments[item.id];
      const unavailable = assignments && Object.values(assignments).some(role =>
        !role.active && !role.startup && (role.selected || !role.optional));
      if (kind === "extractor" && extension && types &&
        sourceCompatibility({ filename: "sample" + extension }, types) === "unsupported") continue;
      const sample = kind === "extractor" ? [".pdf", ".txt", ".csv", ".png"].find(ext =>
        (!extension || ext === extension) && sourceCompatibility({ filename: "sample" + ext }, types ?? {}) === "supported") : undefined;
      checks.push({
        id: `${kind}/${item.id}`, name: assignments && item.model && item.display_name.endsWith(" · " + item.model)
          ? item.display_name.slice(0, -item.model.length - 3) : item.display_name, url: item.base_url || "Built in", kind,
        processorId: item.id, models: summary.processor_models,
        role: actionLabels[processorAction(operation, action)],
        state: warning || unavailable || !item.available ? "Check setup" : "Connected", warning,
        configure: processorDetailsPath(endpoint?.id ?? item.id, Boolean(endpoint)),
        scopes: kind === "embedder" ? ["object", "root"] : scopes,
        formats: kind === "extractor" ? types?.file_extensions : undefined, sample,
        test: !item.base_url && kind !== "enricher" ? undefined : async () => {
          const report = await apiJson<{ results: FlowTestAttempt[] }>("/api/intake/preflight", {
            method: "POST", json: { processors: [{ name: item.id, kind, extensions: sample ? [sample] : ["*"] }] },
          });
          return report.results[0];
        },
      });
    }
  }
  // Offline or disabled registrations still need a path to their settings.
  for (const endpoint of endpoints) {
    if (checks.some(check => check.configure === processorDetailsPath(endpoint.id, true))) continue;
    if (extension && endpoint.kind === "extractor" && endpoint.capabilities &&
      sourceCompatibility({ filename: "sample" + extension }, endpoint.capabilities) === "unsupported") continue;
    checks.push({
      id: "registered/" + endpoint.id, name: endpoint.display_name || endpoint.id, url: endpoint.base_url,
      processorId: endpoint.enabled ? endpoint.processor_id : undefined, models: summary.processor_models,
      kind: endpoint.kind, scopes: endpoint.capabilities?.scope_types, role: "Descriptor", state: endpoint.enabled ? "Registered" : "Disabled", warning: endpoint.model_error ?? undefined,
      configure: processorDetailsPath(endpoint.id, true), test: () => checkProcessorEndpoint(endpoint.id, true),
    });
  }
  return checks;
}

export function otherChecks(summary: SetupSummary, processors: Check[]): Check[] {
  const checks: Check[] = [];
  if (summary.service_control_available) for (const service of summary.services) {
    if (!service.url || [...processors, ...checks].some(check => check.url === service.url)) continue;
    checks.push({
      id: "service/" + service.id, name: service.display_name, url: service.url, role: "Health",
      state: service.status, warning: service.prerequisite ?? undefined, configure: "/services#service-controls",
      test: () => apiJson(`/api/admin/services/${encodeURIComponent(service.id)}/test`, { method: "POST" }),
    });
  }
  return checks;
}
