import StorageOutlined from "@mui/icons-material/StorageOutlined";
import { recordLink } from "../../admin/recordLinks";
// src/features/files/components/FileActionBar.tsx
import { useState } from "react";
import {
  Button,
  Stack,
} from "@mui/material";
import OpenInNewOutlinedIcon from "@mui/icons-material/OpenInNewOutlined";
import CollectionsBookmarkOutlinedIcon from "@mui/icons-material/CollectionsBookmarkOutlined";
import LocalOfferOutlinedIcon from "@mui/icons-material/LocalOfferOutlined";
import DeleteOutlineOutlinedIcon from "@mui/icons-material/DeleteOutlineOutlined";
import { Link, useNavigate } from "react-router-dom";

import { getObjectSourceUrl } from "../../../api/source";
import { AddFileToCollectionDialog } from "../../collections/components/AddFileToCollectionDialog";
import { ManualKeywordsDialog } from "./ManualKeywordsDialog";
import { DeleteObjectDialog } from "./DeleteObjectDialog";

type FileActionBarProps = {
  fileId: string;
};

export function FileActionBar({ fileId }: FileActionBarProps) {
  const navigate = useNavigate();
  const [collectionDialogOpen, setCollectionDialogOpen] = useState(false);
  const [keywordsDialogOpen, setKeywordsDialogOpen] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  return (
    <>
      <Stack direction="row" gap={1} flexWrap="wrap" sx={{ borderTop: 1, borderColor: "divider", pt: 1,
        "& button, & a": { textTransform: "none" } }}>
        <Button
          size="small" color="inherit"
          startIcon={<OpenInNewOutlinedIcon />}
          component="a"
          href={getObjectSourceUrl(fileId)}
          target="_blank"
          rel="noreferrer"
        >
          Open Original File
        </Button>

        <Button
          size="small" color="inherit"
          startIcon={<CollectionsBookmarkOutlinedIcon />}
          onClick={() => setCollectionDialogOpen(true)}
        >
          Add to Collection
        </Button>
        <Button
          size="small" color="inherit"
          startIcon={<LocalOfferOutlinedIcon />}
          onClick={() => setKeywordsDialogOpen(true)}
        >
          Labels & Tags
        </Button>
        <Button component={Link} to={recordLink("documents", { file_id: fileId })}
          size="small" color="inherit" startIcon={<StorageOutlined />}>Inspect record</Button>
        <Button
          size="small" color="error"
          startIcon={<DeleteOutlineOutlinedIcon />}
          onClick={() => setDeleteDialogOpen(true)}
        >
          Delete File Data
        </Button>
      </Stack>

      <AddFileToCollectionDialog
        open={collectionDialogOpen}
        onClose={() => setCollectionDialogOpen(false)}
        fileId={fileId}
      />
      <ManualKeywordsDialog
        open={keywordsDialogOpen}
        onClose={() => setKeywordsDialogOpen(false)}
        fileId={fileId}
      />
      <DeleteObjectDialog
        open={deleteDialogOpen}
        onClose={() => setDeleteDialogOpen(false)}
        onDeleted={() => navigate("/files")}
        fileId={fileId}
      />
    </>
  );
}
