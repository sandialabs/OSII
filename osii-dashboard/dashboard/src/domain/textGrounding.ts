// src/domain/textGrounding.ts
import type { ManifestRecord } from "../api/types";

export function findBestMatchingSegment(params: {
  segments: ManifestRecord[];
  charStart: number | null;
  charEnd: number | null;
}): ManifestRecord | null {
  const { segments, charStart, charEnd } = params;

  if (charStart == null || charEnd == null) {
    return null;
  }

  const textSegments = segments.filter(
    (segment) =>
      segment.kind === "text" &&
      typeof segment.span?.char_start === "number" &&
      typeof segment.span?.char_end === "number",
  );

  const containing = textSegments.find((segment) => {
    const start = segment.span!.char_start;
    const end = segment.span!.char_end;
    return charStart >= start && charEnd <= end;
  });

  if (containing) {
    return containing;
  }

  const overlapping = textSegments.find((segment) => {
    const start = segment.span!.char_start;
    const end = segment.span!.char_end;
    return charStart < end && charEnd > start;
  });

  return overlapping ?? null;
}

export type OcrHit = { segmentId: string; page: number; start: number; end: number };

function wordRegions(segment: ManifestRecord): Record<string, unknown>[] {
  const origin = segment.source_origin ?? {};
  const values = Array.isArray(segment.regions) ? segment.regions
    : Array.isArray(origin.regions) ? origin.regions
    : Array.isArray(origin.bbox) ? [{ ...origin, text: segment.text }] : [];
  return values.filter(value => value && typeof value === "object");
}

function searchWord(value: string) {
  return value.toLowerCase().replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
}

/** A result can span pages. Match a literal phrase inside its saved character range only. */
export function findOcrHit(
  segments: ManifestRecord[], phrase?: string, start?: number | null, end?: number | null,
): OcrHit | undefined {
  if (!phrase || start == null || end == null || start < 0 || end <= start) return;
  const words = phrase.trim().split(/\s+/).map(searchWord);
  if (words.some(word => !word)) return;

  for (const segment of segments) {
    const page = segment.source_origin?.page;
    const span = segment.span;
    if (!span || typeof page !== "number" || span.char_end <= start || span.char_start >= end) continue;
    const regions = wordRegions(segment);
    for (let i = 0; i <= regions.length - words.length; i++) {
      const matches = words.every((word, j) => {
        const region = regions[i + j];
        return region.offset_space === "segment-text" && Array.isArray(region.bbox)
          && typeof region.char_start === "number" && typeof region.char_end === "number"
          && span.char_start + region.char_start >= start && span.char_start + region.char_end <= end
          && typeof region.text === "string" && searchWord(region.text) === word;
      });
      if (matches) return {
        segmentId: segment.id, page, start: regions[i].char_start as number,
        end: regions[i + words.length - 1].char_end as number,
      };
    }
  }
}

/** Optional source geometry stays independent of offsets in derived text. */
export function pageBoundingRegions(segments: ManifestRecord[], page: number, hit?: OcrHit): Array<{ highlighted?: boolean; bbox: [number, number, number, number]; text: string | null; confidence: number | null }> {
  return segments.filter(segment => segment.source_origin?.page === page).flatMap(segment => {
    const origin = segment.source_origin ?? {};
    return wordRegions(segment).flatMap(region => {
      if (!Array.isArray(region.bbox) || region.bbox.length !== 4 || !region.bbox.every(c => typeof c === "number" && Number.isFinite(c))) return [];
      const coordinates = [...region.bbox] as number[];
      const space = region.coordinate_space ?? origin.coordinate_space;
      if (space === "page-pixels") {
        const width = region.page_width ?? origin.page_width, height = region.page_height ?? origin.page_height;
        if (typeof width !== "number" || width <= 0 || typeof height !== "number" || height <= 0) return [];
        coordinates[0] /= width; coordinates[2] /= width; coordinates[1] /= height; coordinates[3] /= height;
      } else if (space != null && space !== "normalized-page") return [];
      if (coordinates.some(c => c < 0 || c > 1) || coordinates[2] <= coordinates[0] || coordinates[3] <= coordinates[1]) return [];
      const confidence = region.confidence;
      const highlighted = hit && hit.segmentId === segment.id && hit.page === page
        && region.offset_space === "segment-text"
        && typeof region.char_start === "number" && typeof region.char_end === "number"
        && region.char_start < hit.end && region.char_end > hit.start;
      return [{ ...(highlighted ? { highlighted: true } : {}), bbox: coordinates as [number, number, number, number], text: typeof region.text === "string" ? region.text : null,
        confidence: typeof confidence === "number" && Number.isFinite(confidence) && confidence >= 0 && confidence <= 1 ? confidence : null }];
    });
  });
}
