import { buildFileRoute } from "../utils/routes";

const digest = /^(?:sha256-)?[0-9a-f]{64}$/i;

export function sourceLabel(number: number, filename?: string | null, sourcePath?: string | null): string {
  for (const value of [filename, sourcePath]) {
    const basename = value?.split(/[/\\]/).pop()?.trim();
    if (basename && !digest.test(basename)) return basename;
  }
  return `Source ${number}`;
}

/** Presentation only. Saved Markdown and canonical source IDs remain intact. */
export function citationMarkdown(markdown: string, references: readonly { file_id?: string | null }[] = []): string {
  const ids = [...new Set(references.flatMap(ref => typeof ref?.file_id === "string" && ref.file_id ? [ref.file_id] : []))];
  const numberedCount = ids.length;
  return markdown.replace(/`+[^`]*`+|(?<!\\)\[(?:Source (\d+)|((?:sha256-)?[0-9a-f]{64}))\](?:\([^\n)]*\))?/gi,
    (original, number: string | undefined, hash: string | undefined) => {
      if (!hash && !number) return original;
      if (number && original.endsWith(")")) return original;
      const fileId = hash
        ? `sha256-${hash.toLowerCase().replace(/^sha256-/, "")}`
        : Number(number) <= numberedCount ? ids[Number(number) - 1] : undefined;
      if (!fileId) return original;
      if (!ids.includes(fileId)) ids.push(fileId);
      const label = `Source ${ids.indexOf(fileId) + 1}`;
      return `[${label}](${buildFileRoute({ fileId })})`;
    });
}
