// src/api/source.ts
export function getObjectSourceUrl(fileId: string): string {
  return `/api/objects/${encodeURIComponent(fileId)}/source`;
}
const officeThumbnailTypes = /\.(doc[xm]|dot[xm]|ppt[xm]|pps[xm]|pot[xm]|xls[xmb]|xlt[xm])$/i;

export function getOfficeThumbnailUrl(fileId: string, filename: string): string | null {
  if (!officeThumbnailTypes.test(filename)) return null;
  return `/api/objects/${encodeURIComponent(fileId)}/thumbnail`;
}
