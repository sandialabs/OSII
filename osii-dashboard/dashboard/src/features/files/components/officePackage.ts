// Read only the parts used in the preview. Never inject document markup, run
// macros or follow external relationships. Only embedded raster images render.
import { BlobWriter, HttpReader, TextWriter, ZipReader, type FileEntry } from "@zip.js/zip.js";

export const elements = (parent: Document | Element, name: string) =>
  Array.from(parent.getElementsByTagNameNS("*", name));
export const attr = (node: Element | undefined, key: string) =>
  node && Array.from(node.attributes).find(a => a.localName === key)?.value;

const imageTypes: Record<string, string> = {
  png: "image/png", jpeg: "image/jpeg", jpg: "image/jpeg", gif: "image/gif", webp: "image/webp",
};

function resolvePart(path: string, target: string) {
  if (/^[a-z]+:|^\/\//i.test(target)) return "";
  return new URL(target, "https://package.invalid/" + path).pathname.substring(1);
}

export async function openOffice(url: string, slides: boolean, signal: AbortSignal) {
  const reader = new ZipReader(new HttpReader(url, {
    useRangeHeader: true, preventHeadRequest: true,
    fetch: (input, init) => fetch(input, { ...init, signal }),
  }), { useWebWorkers: false });
  const files = new Map<string, FileEntry>();
  signal.addEventListener("abort", () => void reader.close(), { once: true });
  for await (const entry of reader.getEntriesGenerator({ signal })) {
    if (files.size > 25000) throw Error("This document has too many parts for a preview.");
    if (!entry.directory) files.set(entry.filename, entry);
  }

  function part(path: string) {
    const file = files.get(path);
    if (!file || file.encrypted) throw Error("This document is incomplete or protected.");
    if (file.uncompressedSize > 24 * 1024 * 1024) throw Error("A document part is too large for the preview.");
    return file;
  }
  async function xml(path: string) {
    const raw = await part(path).getData(new TextWriter(), { signal, checkSignature: true });
    if (/<!DOCTYPE/i.test(raw)) throw Error("Unsupported document markup.");
    const doc = new DOMParser().parseFromString(raw, "application/xml");
    if (elements(doc, "parsererror").length) throw Error("Unreadable document markup.");
    return doc;
  }
  async function relationships(path: string) {
    const rels = path.replace(/([^/]+)$/, "_rels/$1.rels");
    const result = new Map<string, string>();
    if (files.has(rels)) {
      for (const rel of elements(await xml(rels), "Relationship")) {
        const target = attr(rel, "Target"), id = attr(rel, "Id");
        if (target && id && attr(rel, "TargetMode") !== "External") result.set(id, resolvePart(path, target));
      }
    }
    return result;
  }
  async function read(path: string) {
    const [doc, rels] = await Promise.all([xml(path), relationships(path)]);
    const body = elements(doc, slides ? "spTree" : "body")[0] ?? doc.documentElement;
    return { blocks: Array.from(body.children), rels };
  }
  async function image(path: string) {
    const mime = imageTypes[path.split(".").pop()?.toLowerCase() ?? ""];
    if (!mime) throw Error("Unsupported image");
    return part(path).getData(new BlobWriter(mime), { signal, checkSignature: true });
  }

  if (!slides) return { word: await read("word/document.xml"), paths: [], read, image };
  let paths: string[] = [];
  const main = "ppt/presentation.xml";
  if (files.has(main)) {
    const order = elements(await xml(main), "sldId");
    const rels = await relationships(main);
    // The r:id relationship gives presentation order. Numeric slide IDs do not.
    paths = order.map(item => rels.get(Array.from(item.attributes)
      .find(a => a.localName === "id" && a.prefix)?.value ?? "") ?? "");
  }
  if (!paths.length) paths = [...files.keys()].filter(path => /^ppt\/slides\/slide\d+\.xml$/i.test(path))
    .sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
  if (!paths.length) throw Error("No slides found.");
  return { paths, read, image };
}

export type OfficePackage = Awaited<ReturnType<typeof openOffice>>;
export type OfficeContent = Awaited<ReturnType<OfficePackage["read"]>>;
