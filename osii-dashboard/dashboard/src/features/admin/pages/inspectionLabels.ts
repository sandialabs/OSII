import type { DocumentRow } from "../../../api/inspection";

const names: Record<string, string> = {
  "local.native-text": "File text", native_text: "File text", "local.tesseract-page-ocr": "Tesseract OCR",
  "banyan.nemotron-parse": "Banyan OCR", firstN: "Excerpt", "local.extractive-preview": "Excerpt",
  "openai.synthesizer": "AI summary", "ollama.synthesizer": "Ollama", "core.file-summary": "AI summary",
  "core.document-metadata": "AI suggestions", "local.stats-keywords": "Word frequencies",
  stats_keywords: "Word frequencies", "core.file-topics": "AI topics",
};
const flags: Record<string, string> = {
  document_metadata: "metadata", syntheses: "summary", embeddings: "search index",
  search_chunks: "search passages", enrichments: "enrichments",
};

export function friendly(id: string | null) {
  return id && Object.prototype.hasOwnProperty.call(names, id) ? names[id] : id?.replace(/[_-]/g, " ") || "Saved";
}

export function missingText(doc: DocumentRow) {
  return !doc.edited && (!doc.primary_id || doc.text_chars === 0);
}

export function textLabel(doc: DocumentRow) {
  if (missingText(doc)) return "Missing";
  if (doc.edited) return "Edited";
  if (doc.page_ocr_count) return `PDF text + OCR (${doc.page_ocr_count} ${doc.page_ocr_count === 1 ? "page" : "pages"})`;
  const label = friendly(doc.extractor);
  return label === "File text" && doc.filename?.toLowerCase().endsWith(".pdf") ? "PDF text" : label;
}

export function summaryLabel(doc: DocumentRow) {
  if (!doc.summary_origin) return "Missing";
  if (doc.summary_origin === "human") return "Protected edit";
  return doc.summary_model?.split("/").pop() || friendly(doc.summary_processor);
}

export function reviewLabel(doc: DocumentRow) {
  const items = doc.flagged.split(", ").filter(Boolean).map(key => Object.prototype.hasOwnProperty.call(flags, key) ? flags[key] : key);
  if (doc.changed_inputs) items.push("changed inputs");
  return items.length ? "Review " + [...new Set(items)].join(", ") : "";
}

export function suggestion(doc: DocumentRow, indexKnown: boolean) {
  if (missingText(doc)) return "Read text";
  if (reviewLabel(doc)) return reviewLabel(doc);
  if (!doc.summary_origin) return "Write summary";
  if (summaryLabel(doc) === "Excerpt") return "Replace excerpt";
  if (indexKnown && !doc.indexes) return "Index text";
  return "";
}
