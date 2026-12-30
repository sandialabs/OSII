import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { useSaveList } from "../../../components/ListHistory";
import { useMemo, useState } from "react";
import {
  Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Tooltip,
} from "@mui/material";
import RemoveCircleOutline from "@mui/icons-material/RemoveCircleOutline";
import { useLocation, useNavigate } from "react-router-dom";
import type { CollectionResource } from "../../../api/types";
import { useFileSelection } from "../../../components/discovery/useFileSelection";
import { toFileCardModel, type FileCardModel } from "../../../domain/files";
import { useRemoveCollectionMember } from "../../../hooks/useCollections";
import { useScopeSummaries } from "../../../hooks/useScopeSummaries";
import { buildFileRoute } from "../../../utils/routes";
import { FileGrid } from "../../files/components/FileGrid";

export function CollectionFileGrid({ collection }: { collection: CollectionResource }) {
  const { id, name } = collection;
  const selection = useFileSelection();
  const navigate = useNavigate();
  const { state } = useLocation();
  const save = useSaveList();
  const summaries = useScopeSummaries({ scope_type: "collection", collection_id: id });
  const files = useMemo(() => (summaries.data?.summaries ?? []).map(toFileCardModel), [summaries.data]);
  const [removing, setRemoving] = useState<FileCardModel | null>(null);
  const remove = useRemoveCollectionMember(id);
  const cancel = () => setRemoving(null);

  return <>
    <FileGrid
      files={files}
      {...selection.choice}
      toolbarActions={files.length > 0 && <>{selection.controls}
        {!selection.active && <ProcessingOptions label={"Collection · " + name} scope={{ scope_type: "collection", collection_id: id }} />}
      </>}
      isLoading={summaries.isLoading}
      isError={summaries.isError}
      error={summaries.error}
      emptyMessage="Choose Add files to start this collection."
      onOpen={fileId => navigate(buildFileRoute({ fileId }), {
        state: { fromCollection: { id, name }, returnList: save(fileId), overview: state?.overview },
      })}
      fileAction={selection.active ? undefined : file =>
        <Tooltip title="Remove from collection">
          <IconButton size="small" aria-label={`Remove ${file.title} from collection`}
            onClick={() => { remove.reset(); setRemoving(file); }}>
            <RemoveCircleOutline fontSize="small" />
          </IconButton>
        </Tooltip>}
    />
    <Dialog open={!!removing} onClose={cancel} maxWidth="xs">
      <DialogTitle>Remove from collection?</DialogTitle>
      <DialogContent sx={{ overflowWrap: "anywhere" }}>
        <strong>{removing?.title}</strong> will stay in your library and any other collections.
        {remove.isError && <Alert severity="error">{remove.error.message}</Alert>}
      </DialogContent>
      <DialogActions>
        <Button onClick={cancel}>Cancel</Button>
        <Button variant="contained" disabled={remove.isPending}
          onClick={() => removing && remove.mutate(removing.fileId, { onSuccess: cancel })}>Remove</Button>
      </DialogActions>
    </Dialog>
  </>;
}
