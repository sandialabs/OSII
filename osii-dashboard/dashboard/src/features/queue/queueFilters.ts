import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { queueStages, type QueueFilters } from "../../api/queue";

export const initialFilters: QueueFilters = {
  view: "current", group: "", query: "", kind: "all", stage: "all", disposition: "all", sort: "work", descending: false, offset: 0, limit: 50,
};

export const scopeOptions = { all: "All scopes", object: "Files", folder: "Folders", collection: "Collections", root: "Library" };
export const dispositions = {
  all: "All dispositions", active: "Active", paused: "Paused", failed: "Needs attention", completed: "Completed", cancelled: "Cancelled", skipped: "Skipped",
};

function fromParams(params: URLSearchParams): QueueFilters {
  const filters = { ...initialFilters };
  if (params.get("view") === "history") {
    filters.view = "history";
    const group = params.get("group");
    if (group && /^[0-9a-f]{32}$/.test(group)) filters.group = group;
  }
  const sort = params.get("sort") as QueueFilters["sort"];
  const stage = params.get("stage") as QueueFilters["stage"];
  const kind = params.get("kind") as QueueFilters["kind"];
  const disposition = params.get("disposition") as QueueFilters["disposition"];
  if (Object.keys(scopeOptions).includes(kind)) filters.kind = kind;
  if (Object.keys(dispositions).includes(disposition)) filters.disposition = disposition;
  if ([...queueStages, "all"].includes(stage)) filters.stage = stage;
  if ([...queueStages, "target", "tool", "status", "updated"].includes(sort)) {
    filters.sort = sort;
    filters.descending = params.get("descending") === "true";
  }
  filters.query = (params.get("query") ?? "").slice(0, 240);
  const limit = Number(params.get("limit"));
  if ([25, 50, 100].includes(limit)) filters.limit = limit;
  const offset = Number(params.get("offset"));
  if (Number.isSafeInteger(offset) && offset > 0 && offset % filters.limit === 0) filters.offset = offset;
  return filters;
}

/** Back from a run restores the same page, filters and sort. File selections stay in memory. */
export function useQueueFilters() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => fromParams(params), [params]);
  const change = useCallback((patch: Partial<QueueFilters>) => {
    const next = { ...filters, offset: 0, ...patch };
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(next)) {
      if (value !== initialFilters[key as keyof QueueFilters]) search.set(key, String(value));
    }
    setParams(search, { replace: true });
  }, [filters, setParams]);
  return { filters, change };
}
