import { useSaveList } from "../../../components/ListHistory";
import { ToolHistory } from "../../../components/discovery/ToolHistory";
import { type ReactNode } from "react";
import { Stack, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from "@mui/material";
import { FormatListBulleted, GridViewOutlined, TableRowsOutlined, AccountTreeOutlined, ViewListOutlined } from "@mui/icons-material";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { buildFileRoute } from "../../../utils/routes";
import { FileDisplaySettings } from "../../files/components/FileDisplaySettings";

export type FileView = "compact" | "list" | "icons";

export function useFileBrowser(defaultView: FileView) {
  const location = useLocation();
  const save = useSaveList();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const view = params.get("view");
  return {
    view: view === "compact" || view === "icons" || view === "list" ? view : defaultView,
    openFile: (fileId: string) => {
      navigate(buildFileRoute({ fileId }), {
        state: { filesFrom: location.pathname + location.search, returnList: save(fileId) },
      });
    },
  } as const;
}

export function FilesToolbar({ tree = false, view, children }: {
  tree?: boolean; view: FileView; children: ReactNode;
}) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { openFile } = useFileBrowser(view);
  return <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
    <Typography component="h1" variant="h5" fontWeight={700}>Files</Typography>
    <ToggleButtonGroup size="small" exclusive aria-label="File organization" value={tree ? "tree" : "flat"}
      sx={{ "& button": { textTransform: "none", gap: 0.5, py: 0.55, px: 1.25 } }}
      onChange={(_, next) => {
        if (!next) return;
        // Keep deep links using ?view= and remember only explicit overrides
        // when switching back. A folder's list should never change Flat.
        const updated = new URLSearchParams(params);
        const previous = params.get("view");
        const destination = params.get(next + "View");
        updated.delete(next + "View");
        updated.delete("view");
        if (previous) updated.set(tree ? "treeView" : "flatView", previous);
        if (destination) updated.set("view", destination);
        navigate({ pathname: next === "tree" ? "/browse" : "/files", search: updated.toString() });
      }}>
      <ToggleButton value="flat"><FormatListBulleted fontSize="small" />Flat</ToggleButton>
      <ToggleButton value="tree"><AccountTreeOutlined fontSize="small" />Tree</ToggleButton>
    </ToggleButtonGroup>
    <ToolHistory tool="files" openFile={openFile} />
    {children}
    <Stack direction="row" alignItems="center" gap={0.5} sx={{ ml: "auto" }}>
      <ToggleButtonGroup size="small" exclusive value={view} aria-label="File display"
        sx={{ "& button": { p: 0.7 } }} onChange={(_, next) => {
          if (next) {
            const updated = new URLSearchParams(params);
            updated.set("view", next);
            setParams(updated, { replace: true });
          }
        }}>
        <Tooltip title="Compact list"><ToggleButton value="compact" aria-label="Compact list"><ViewListOutlined fontSize="small" /></ToggleButton></Tooltip>
        <Tooltip title="Details"><ToggleButton value="list" aria-label="Details view"><TableRowsOutlined fontSize="small" /></ToggleButton></Tooltip>
        <Tooltip title="Thumbnails"><ToggleButton value="icons" aria-label="Thumbnail view"><GridViewOutlined fontSize="small" /></ToggleButton></Tooltip>
      </ToggleButtonGroup>
      <FileDisplaySettings />
    </Stack>
  </Stack>;
}
