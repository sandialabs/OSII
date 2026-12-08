import { useId, useState, type ReactNode } from "react";
import KeyboardArrowDown from "@mui/icons-material/KeyboardArrowDown";
import KeyboardArrowUp from "@mui/icons-material/KeyboardArrowUp";
import { Box, Chip, IconButton, List, ListItemButton, ListSubheader, Paper, Stack, Tooltip, Typography } from "@mui/material";
import { DocumentSplitPane } from "./SplitFileView";

export type DocumentViewMode = "source" | "split" | "text";

export type DocumentProductGroup = {
  label: string;
  entries: { id: string; label: string; detail?: string; primary?: boolean }[];
};

export function DocumentWorkspace({ header, groups, selected, onSelect, catalogStatus, sourcePane, children }: {
  header: ReactNode;
  groups: DocumentProductGroup[];
  selected: string;
  onSelect: (id: string) => void;
  catalogStatus?: ReactNode;
  sourcePane?: ReactNode;
  children: ReactNode;
}) {
  const productsId = useId();
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("osii:file-products-collapsed") === "true"; }
    catch { return false; }
  });
  const label = collapsed ? "Expand file products" : "Collapse file products";
  return (
    <Stack spacing={2}>
      {header}
      <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", md: collapsed ? "minmax(0, 1fr)" : "240px minmax(0, 1fr)" }, gap: 2, alignItems: "start" }}>
        <Paper component="nav" aria-label="File products" variant="outlined" sx={{ maxHeight: { xs: 250, md: "calc(100vh - 120px)" }, overflow: "auto", position: { md: collapsed ? "static" : "sticky" }, top: 80 }}>
          <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ px: 1.5, py: 0.5 }}>
            <Typography component="h2" variant="subtitle1" fontWeight={750}>File products</Typography>
            <Tooltip title={label}>
              <IconButton size="small" aria-label={label} aria-expanded={!collapsed} aria-controls={productsId} onClick={() => {
                setCollapsed(!collapsed);
                try { localStorage.setItem("osii:file-products-collapsed", String(!collapsed)); } catch { /* Use the current view's setting. */ }
              }}>{collapsed ? <KeyboardArrowDown /> : <KeyboardArrowUp />}</IconButton>
            </Tooltip>
          </Stack>
          <Box id={productsId} hidden={collapsed}>
            {catalogStatus}
            {groups.map(group => (
              <List key={group.label} dense disablePadding aria-label={group.label}
                sx={{ borderTop: 1, borderColor: "divider", pb: 0.5 }}
                subheader={<ListSubheader disableSticky sx={{ px: 1.5, py: 0.5, lineHeight: 2,
                  bgcolor: "action.hover", color: "text.primary", fontWeight: 700 }}>{group.label}</ListSubheader>}>
                {group.entries.map(entry => (
                  <ListItemButton key={entry.id} selected={selected === entry.id} aria-current={selected === entry.id ? "true" : undefined}
                    onClick={() => onSelect(entry.id)} sx={{ mx: 0.5, px: 1, mt: 0.5, borderRadius: 1 }}>
                    <Stack minWidth={0}>
                      <Stack direction="row" alignItems="center" spacing={0.75} flexWrap="wrap" useFlexGap>
                        <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>{entry.label}</Typography>
                        {entry.primary && <Chip size="small" variant="outlined" label="Primary" sx={{ height: 18 }} />}
                      </Stack>
                      {entry.detail && <Typography variant="caption" color="text.secondary">{entry.detail}</Typography>}
                    </Stack>
                  </ListItemButton>
                ))}
              </List>
            ))}
          </Box>
        </Paper>
        <Box component="section" aria-labelledby="file-product-title" sx={{ minWidth: 0 }}>
          {sourcePane ? <DocumentSplitPane source={sourcePane}>{children}</DocumentSplitPane> : children}
        </Box>
      </Box>
    </Stack>
  );
}
