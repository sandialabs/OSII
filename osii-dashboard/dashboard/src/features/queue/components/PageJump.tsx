import { useState } from "react";
import { Box, TextField } from "@mui/material";

type Props = {
  label: string;
  offset: number;
  limit: number;
  total: number;
  disabled: boolean;
  go: (offset: number) => void;
};

export function PageJump({ label, offset, limit, total, disabled, go }: Props) {
  const [draft, setDraft] = useState<string>();
  const pages = Math.ceil(total / limit);
  if (pages < 3) return null;
  const page = Math.floor(offset / limit) + 1;
  const commit = () => {
    const value = Number(draft);
    setDraft(undefined);
    if (!disabled && draft && Number.isSafeInteger(value)) {
      const next = Math.min(pages, Math.max(1, value));
      if (next !== page) go((next - 1) * limit);
    }
  };
  return <Box component="label" sx={{ display: "inline-flex", gap: 0.5, fontSize: 12, alignItems: "center", whiteSpace: "nowrap" }}>
    Page
    <TextField size="small" disabled={disabled} value={draft ?? String(page)}
      onFocus={event => event.target.select()} onBlur={commit}
      onChange={event => setDraft(event.target.value.replace(/[^0-9]/g, ""))}
      onKeyDown={event => {
        if (event.key === "Enter") commit();
        if (event.key === "Escape") setDraft(undefined);
      }}
      slotProps={{ htmlInput: { "aria-label": label, inputMode: "numeric", maxLength: 12 } }}
      sx={{ width: Math.max(54, 22 + 9 * String(pages).length), "& input": { fontSize: 13, textAlign: "right", px: 1, py: 0.4 } }} />
    / {pages.toLocaleString()}
  </Box>;
}
