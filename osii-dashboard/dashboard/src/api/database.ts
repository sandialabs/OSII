import { apiJson } from "./client";

export type DatabaseSchema = {
  available: boolean; backend: string; detail?: string;
  tables: { name: string; columns: { name: string; type: string }[] }[];
  limits?: { rows: number; columns: number; cell_characters: number; bytes: number; statement_timeout_ms: number };
};
export type DatabaseResult = {
  columns: { key: string; label: string; data_type: "json" }[];
  rows: Record<string, unknown>[]; row_count: number; limited: boolean;
  warnings?: string[]; as_of?: string;
  truncated_cells: number; elapsed_ms: number; read_only: boolean;
};
const databaseUrl = (operation: string, scan?: string) =>
  "/api/admin/database/" + operation + (scan ? "?" + new URLSearchParams({ scan }) : "");
export const getDatabaseSchema = (scan?: string) =>
  apiJson<DatabaseSchema>(databaseUrl("schema", scan), { cache: "no-store" });
export const queryDatabase = (sql: string, limit: number, scan?: string) =>
  apiJson<DatabaseResult>(databaseUrl("query", scan), { method: "POST", cache: "no-store", json: { sql, limit } });

export type RecordKey = Record<string, string>;
export type ViewerTable = { name: string; label: string; key: string[]; source: string };
export type ViewerSources = { backend: "sidecar" | "postgres" | "scan"; tables: ViewerTable[] };
export type RecordItem = { key: RecordKey; title: string; hint: string };
export type RecordPage = { rows: RecordItem[]; next: number | null; previous: number | null };
type Part = { json: string; version: string; next: number | null };

const records = "/api/admin/database/records";
export const getSources = (scan: string | undefined, signal: AbortSignal) =>
  apiJson<ViewerSources>(records + (scan ? "?scan=" + encodeURIComponent(scan) : ""), { signal, cache: "no-store" });

export function getRecords(table: string, filters: RecordKey, search: string, offset: number, scan: string | undefined, signal: AbortSignal) {
  return apiJson<RecordPage>(records + "/list", { method: "POST", json: { table, filters, search, offset, scan }, signal });
}

export async function getRow(table: string, key: RecordKey, scan: string | undefined, signal: AbortSignal) {
  const parts: string[] = [];
  let start = 0;
  let version: string | undefined;
  for (;;) {
    const part: Part = await apiJson<Part>(records + "/row", {
      method: "POST", json: { table, key, scan, start }, signal,
    });
    if (version && version !== part.version) throw new Error("The row changed while loading. Refresh to get the latest version.");
    parts.push(part.json);
    if (part.next === null) return parts.join("");
    if (part.next <= start) throw new Error("Invalid record position. Refresh and try again.");
    version = part.version;
    start = part.next;
  }
}
