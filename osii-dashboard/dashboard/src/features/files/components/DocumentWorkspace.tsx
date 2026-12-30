import { useId, useState, type ReactNode } from "react";
import { Box, Breadcrumbs, Button, Chip, Collapse, IconButton, ListSubheader, Menu, MenuItem, Paper, Stack, Tooltip, Typography } from "@mui/material";
import { ArticleOutlined, InfoOutlined, KeyboardArrowDown, KeyboardArrowUp, ViewColumnOutlined } from "@mui/icons-material";
import { Link } from "react-router-dom";
import { DocumentSplitPane } from "./SplitFileView";

export type DocumentViewMode = "source" | "split" | "text";

export type DocumentProductGroup = {
  label: string;
  entries: { id: string; label: string; detail?: string; primary?: boolean }[];
};

export function DocumentWorkspace({ filename, parents, sourceAction, title, groups, selected, onSelect, catalogStatus,
  split, toggleSplit, details, detailsOpen, toggleDetails, sourcePane, children }: {
  sourceAction?: ReactNode;
  filename: string;
  parents: { label: string; to: string; state?: unknown }[];
  title: string;
  groups: DocumentProductGroup[];
  selected: string;
  onSelect: (id: string) => void;
  catalogStatus?: ReactNode;
  split: boolean;
  toggleSplit: () => void;
  details: ReactNode;
  detailsOpen: boolean;
  toggleDetails: () => void;
  sourcePane?: ReactNode;
  children: ReactNode;
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const detailsId = useId();
  const menuId = useId();
  return (
    <Stack spacing={1}>
      <Stack direction="row" alignItems="center" flexWrap="wrap" gap={0.75}>
        <Breadcrumbs aria-label="Breadcrumbs" separator="›" sx={{
          flex: "1 1 320px", minWidth: 0, "& ol": { flexWrap: "nowrap" }, "& li": { minWidth: 0 },
          "& a": { color: "inherit", textDecoration: "none", "&:hover": { textDecoration: "underline" } },
        }}>
          {parents.map(parent => <Link key={parent.to} to={parent.to} state={parent.state} title={parent.label}
            style={{ display: "block", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{parent.label}</Link>)}
          <Typography noWrap title={filename} aria-current="page" component="h1" variant="h6" fontWeight={700} color="text.primary">
            {filename}
          </Typography>
        </Breadcrumbs>
        {sourceAction}
        <Typography component="h2" aria-label={title} variant="body2" sx={{ minWidth: 0, maxWidth: "100%" }}>
          <Tooltip title="Choose original, text, summary or other saved views" describeChild>
            <Button variant="outlined" color="inherit" size="small" aria-label="Choose document view"
              aria-controls={anchor ? menuId : undefined} aria-expanded={Boolean(anchor)} aria-haspopup="menu"
              endIcon={<KeyboardArrowDown />} onClick={event => setAnchor(event.currentTarget)}
              sx={{ maxWidth: "min(260px, 100%)", textTransform: "none", borderColor: "divider" }}>
              <Typography component="span" noWrap variant="inherit">{title}</Typography>
            </Button>
          </Tooltip>
        </Typography>
        <Menu id={menuId} anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}
          MenuListProps={{ dense: true, "aria-label": "Document views" }} slotProps={{ paper: { sx: { maxHeight: "70vh" } } }}>
          {groups.flatMap(group => [
            <ListSubheader disableSticky key={group.label} sx={{ lineHeight: "28px", bgcolor: "action.hover", fontWeight: 700 }}>
              {group.label}
            </ListSubheader>,
            ...group.entries.map(entry => <MenuItem key={entry.id} selected={selected === entry.id}
              onClick={() => { setAnchor(null); onSelect(entry.id); }} sx={{ gap: 1, whiteSpace: "normal", overflowWrap: "anywhere" }}>
              {entry.label}
              {entry.primary && <Chip label="Primary" variant="outlined" size="small" sx={{ height: 18 }} />}
              {entry.detail && <Typography variant="caption" color="text.secondary">{entry.detail}</Typography>}
            </MenuItem>),
          ])}
        </Menu>
        <Tooltip title={split ? "Single view" : "Compare side by side"}>
          <IconButton size="small" aria-label={split ? "Single view" : "Split view"} aria-pressed={split} onClick={toggleSplit}>
            {split ? <ArticleOutlined fontSize="small" /> : <ViewColumnOutlined fontSize="small" />}
          </IconButton>
        </Tooltip>
        <Button size="small" color="inherit" aria-expanded={detailsOpen} aria-controls={detailsId}
          startIcon={<InfoOutlined />} endIcon={detailsOpen ? <KeyboardArrowUp /> : <KeyboardArrowDown />}
          onClick={toggleDetails} sx={{ textTransform: "none" }}>File details</Button>
      </Stack>
      <Collapse id={detailsId} in={detailsOpen} mountOnEnter>
        <Paper component="section" aria-label="File details" variant="outlined" sx={{ p: 1.5 }}>{details}</Paper>
      </Collapse>
      {catalogStatus}
      <Box component="section" aria-label={title} sx={{ minWidth: 0 }}>
        {sourcePane ? <DocumentSplitPane source={sourcePane}>{children}</DocumentSplitPane> : children}
      </Box>
    </Stack>
  );
}
