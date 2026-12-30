import { searchLabel } from "../../../domain/searchLabels";
import { MenuItem, TextField } from "@mui/material";

export type SearchMode = "lexical" | "hybrid" | "semantic";
export function SearchModeSelect({ value, onChange }: { value: SearchMode; onChange: (value: SearchMode) => void }) {
  return <TextField select size="small" label="Search mode" value={value} onChange={e => onChange(e.target.value as SearchMode)} sx={{ minWidth: 195 }}
    helperText={value === "lexical" ? "Match words in saved text" : value === "hybrid" ? "Use keywords and AI-powered search" : "Find similar meanings"}>
    {["lexical", "hybrid", "semantic"].map(mode => <MenuItem key={mode} value={mode}>{searchLabel(mode)}</MenuItem>)}
  </TextField>;
}
