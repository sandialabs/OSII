import { Stack } from "@mui/material";
import type { ScopeDescribeRequest } from "../../api/types";
import { SourcePicker } from "./SourcePicker";
import { asScope, scopeKey, type Source } from "./sources";

export function ScopePicker({ value, onChange, allowedTypes = ["root", "folder", "collection", "object"],
  disabled = false, stacked = false, label = "Source" }: {
  value: ScopeDescribeRequest; onChange: (scope: ScopeDescribeRequest, item?: Source) => void;
  allowedTypes?: ScopeDescribeRequest["scope_type"][]; disabled?: boolean; stacked?: boolean;
  label?: string;
}) {
  const key = scopeKey(value);
  return <Stack direction={stacked ? "column" : "row"} alignItems={stacked ? "stretch" : "center"}
    sx={{ minWidth: 0, maxWidth: stacked ? "100%" : "min(100%, 340px)", flexWrap: "wrap" }} gap={.5}>
    <SourcePicker label={label} value={key} allowed={allowedTypes} disabled={disabled}
      onPick={(source, item) => onChange(asScope(source), item)} />
  </Stack>;
}
