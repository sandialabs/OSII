import { searchLabel } from "../../domain/searchLabels";
import { useState } from "react";
import { ConfirmRemoval } from "./HistoryControls";
import HistoryOutlinedIcon from "@mui/icons-material/HistoryOutlined";
import {
  Button,
  Card,
  CardContent,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  Typography,
} from "@mui/material";

import type { ActivityHistoryEntry } from "../../utils/activityHistory";

function scopeLabel(entry: ActivityHistoryEntry): string {
  if (entry.scope.scope_type === "root") return "All files";
  if (entry.scope.scope_type === "collection") return `Collection · ${entry.scope.collection_id}`;
  if (entry.scope.scope_type === "folder") return `Folder · ${entry.scope.folder_id}`;
  return `File · ${entry.scope.file_id}`;
}

export function RecentActivity({
  entries,
  onSelect,
  onDelete,
  onClear,
  titleId,
}: {
  entries: ActivityHistoryEntry[];
  onSelect: (entry: ActivityHistoryEntry) => void;
  onDelete: (id: string) => void;
  onClear: () => void;
  titleId?: string;
}) {
  const [confirmClear, setConfirmClear] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const title = "Recent searches";
  const visibleEntries = showAll ? entries : entries.slice(0, 5);

  return <>
    <Card variant="outlined">
      <CardContent>
        <Stack spacing={1.25}>
          <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={1}>
            <Stack direction="row" spacing={1} alignItems="center">
              <HistoryOutlinedIcon color="action" fontSize="small" />
              <Typography id={titleId} variant="subtitle1" fontWeight={700}>{title}</Typography>
            </Stack>
            {entries.length > 0 ? <Button size="small" color="inherit" onClick={() => setConfirmClear(true)}>Clear all</Button> : null}
          </Stack>
          <Typography variant="caption" color="text.secondary">
            Browser shortcuts · Select a prompt to reuse it.
          </Typography>
          {entries.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              Your recent searches will appear here.
            </Typography>
          ) : (
            <Stack spacing={0.5}>
              {visibleEntries.map((entry) => (
                <Stack key={entry.id} direction="row" alignItems="center" spacing={0.5}>
                  <Button
                    color="inherit"
                    onClick={() => onSelect(entry)}
                    sx={{ flex: 1, justifyContent: "flex-start", textAlign: "left", textTransform: "none", py: 0.75 }}
                  >
                    <Stack alignItems="flex-start" sx={{ minWidth: 0 }}>
                      <Typography variant="body2" noWrap sx={{ maxWidth: "100%" }}>{entry.text}</Typography>
                      <Typography variant="caption" color="text.secondary">
                        {scopeLabel(entry)}{entry.mode ? ` · ${searchLabel(entry.mode)}` : ""} · {new Date(entry.timestamp).toLocaleString()}
                      </Typography>
                    </Stack>
                  </Button>
                  <ConfirmRemoval label={`Delete ${entry.text} from history`} question="Remove this shortcut?"
                    detail={entry.text} remove={() => onDelete(entry.id)} />
                </Stack>
              ))}
              {entries.length > 5 ? (
                <Button size="small" color="inherit" onClick={() => setShowAll((current) => !current)} sx={{ alignSelf: "flex-start" }}>
                  {showAll ? "Show less" : `Show all ${entries.length}`}
                </Button>
              ) : null}
            </Stack>
          )}
        </Stack>
      </CardContent>
    </Card>
    <Dialog open={confirmClear} onClose={() => setConfirmClear(false)} maxWidth="xs" fullWidth>
      <DialogTitle>Clear {title.toLowerCase()}?</DialogTitle>
      <DialogContent><Typography variant="body2">This removes the saved prompts from this browser only.</Typography></DialogContent>
      <DialogActions>
        <Button onClick={() => setConfirmClear(false)}>Cancel</Button>
        <Button color="error" onClick={() => { onClear(); setConfirmClear(false); }}>Clear all</Button>
      </DialogActions>
    </Dialog>
  </>;
}
