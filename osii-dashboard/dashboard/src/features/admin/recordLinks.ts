import type { RecordKey, ViewerSources } from "../../api/database";

export const viewerPath = "/tools/data";

export function recordLink(table: string, filters: RecordKey = {}, scan?: string) {
  return { pathname: viewerPath, search: new URLSearchParams({ table, ...(scan ? { scan } : {}), ...filters }).toString() };
}

// Links use the same keys as the stored relationships. The server still validates every filter.
export function relatedRows({ backend, tables }: ViewerSources, table: string, key: RecordKey) {
  const links: { table: string; filters: RecordKey; label: string }[] = [];
  const add = (label: string, table: string, filters: RecordKey) => links.push({ label, table, filters });
  if (backend === "scan") {
    if (table === "folders") add("Files in folder", "files", { folder: key.id });
    return links;
  }
  const postgres = backend === "postgres";
  if (table === "documents") {
    const file = { file_id: key.file_id };
    add("Text versions", postgres ? "extractions" : "extraction_variants", file);
    if (postgres) {
      add("Chunks", "chunks", file);
      add("Artifacts", "artifacts", file);
    } else {
      add("Memberships", "collection_documents", file);
    }
  }
  if (table === "collections" && !postgres) add("Members", "collection_documents", { collection_id: key.id });
  if (table === "collection_documents") add("Collection", "collections", { id: key.collection_id });
  if (key.file_id && table !== "documents") add("File", "documents", { file_id: key.file_id });
  if (table === "scope_products") add("Revisions", "scope_revisions", { product_id: key.id });

  const scope = table === "documents" ? ["object", key.file_id]
    : table === "folders" ? ["folder", key.folder_id]
    : table === "collections" ? ["collection", key.id]
    : table === "catalog_meta" || table === "datasets" ? ["root", "root"] : null;
  if (scope) {
    const address = { scope_type: scope[0], scope_id: scope[1] };
    add(postgres ? "Products" : "Artifacts", postgres ? "scope_products" : "artifacts", address);
    if (tables.some(t => t.name === "product_history")) add("History", "product_history", address);
  }
  return links;
}
