export function searchLabel(mode: string) {
  switch (mode) {
    case "semantic": return "AI-powered search";
    case "lexical": return "Keyword search";
    case "hybrid": return "Combined search";
    default: return mode;
  }
}
