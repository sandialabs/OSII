import { ListHistory, useListState } from "../../../components/ListHistory";
import { AccentPicker } from "../../library/LibraryStyle";
import { useEffect, useState } from "react";
import {
  Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, Divider,
  IconButton, ListItemIcon, Menu, MenuItem, Stack, TextField, Tooltip, Typography,
} from "@mui/material";
import {
  AddOutlined, AssessmentOutlined, AutoStoriesOutlined, ChatOutlined, DeleteOutline,
  DownloadOutlined, EditOutlined, FactCheckOutlined, MoreHoriz, QueryStatsOutlined,
  SearchOutlined, StorageOutlined, SummarizeOutlined,
} from "@mui/icons-material";
import { Link, useNavigate, useParams } from "react-router-dom";

import { useBrowsingScope } from "../../../app/providers/BrowsingScopeProvider";
import { AskSources } from "../../../components/discovery/AskSources";
import { rememberSource } from "../../../components/discovery/sources";
import { PageBreadcrumbs } from "../../../components/workbench/PageBreadcrumbs";
import { useCollection, useDeleteCollection, useUpdateCollection } from "../../../hooks/useCollections";
import { buildCollectionRoute } from "../../../utils/routes";
import { recordLink } from "../../admin/recordLinks";
import { AddFilesToCollectionDialog } from "../components/AddFilesToCollectionDialog";
import { CollectionFileGrid } from "../components/CollectionFileGrid";
import { CollectionHeader } from "../components/CollectionHeader";

export function CollectionPage() {
  const { collectionId = "" } = useParams();
  return <ListHistory key={collectionId}><CollectionDetails collectionId={collectionId} /></ListHistory>;
}

function CollectionDetails({ collectionId }: { collectionId: string }) {
  const navigate = useNavigate();
  const { setCollectionScope } = useBrowsingScope();
  const { data, isLoading, isError, error } = useCollection(collectionId);
  const collection = data?.collection;
  const update = useUpdateCollection(collectionId);
  const remove = useDeleteCollection();

  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [dialog, setDialog] = useState<"edit" | "delete" | "add" | null>(null);
  const [name, setName] = useState("");
  const [color, setColor] = useState("");
  const [description, setDescription] = useState("");
  const [expanded, setExpanded] = useListState("description", false);
  const close = () => setDialog(null);

  useEffect(() => {
    if (collection) {
      rememberSource({ kind: "collection", id: collection.id });
      setCollectionScope(collection.id, collection.name);
    }
  }, [collection, setCollectionScope]);

  if (!collection) return (
    <Stack spacing={1.5}>
      <PageBreadcrumbs parents={[{ label: "Collections", to: "/collections" }]} current="Collection" />
      {isLoading ? <Typography>Loading collection…</Typography>
        : isError ? <Alert severity="error">Failed to load collection. {error.message}</Alert>
        : <Alert severity="info">Collection not found.</Alert>}
    </Stack>
  );

  const path = buildCollectionRoute(collection.id);
  const scope = { scope_type: "collection", collection_id: collection.id } as const;
  const query = new URLSearchParams(scope);
  const count = collection.document_count;
  const about = collection.description?.trim();
  return (
    <Stack spacing={1.5}>
      <CollectionHeader collection={collection} actions={
        <Stack direction="row" gap={0.5} alignItems="center" flexWrap="wrap" sx={{
          "& .MuiButton-root": { textTransform: "none" },
          "& .MuiButton-startIcon": { display: { xs: "none", sm: "inherit" } },
        }}>
          {count > 0 && <AskSources scope={scope} label="Ask a question" />}
          <Button component={Link} to={path + "/wikis"} size="small" color="inherit"
            startIcon={<AutoStoriesOutlined />}>Wikis</Button>
          <Button size="small" variant="contained" startIcon={<AddOutlined />} onClick={() => setDialog("add")}>
            Add files
          </Button>
          <Tooltip title="Collection actions">
            <IconButton size="small" aria-label="Collection actions" aria-haspopup="menu" aria-expanded={!!anchor}
              onClick={event => setAnchor(event.currentTarget)}><MoreHoriz /></IconButton>
          </Tooltip>
        </Stack>
      }>
        {about && <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>
          {about.length <= 150 || expanded ? about : about.slice(0, 150).trimEnd() + "…"}
          {about.length > 150 && <Button size="small" color="secondary" aria-expanded={expanded}
            sx={{ py: 0, minWidth: 0, textTransform: "none" }} onClick={() => setExpanded(!expanded)}>
            {expanded ? "Show less" : "Show more"}
          </Button>}
        </Typography>}
      </CollectionHeader>

      <CollectionFileGrid key={collection.id} collection={collection} />

      <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)} onClick={() => setAnchor(null)}
        MenuListProps={{ dense: true, "aria-label": "Collection actions" }}
        anchorOrigin={{ horizontal: "right", vertical: "bottom" }} transformOrigin={{ horizontal: "right", vertical: "top" }}>
        <MenuItem component={Link} to={path + "/overview"}><ListItemIcon><QueryStatsOutlined /></ListItemIcon>Collection overview</MenuItem>
        <MenuItem component={Link} to={path + "/results"}><ListItemIcon><AssessmentOutlined /></ListItemIcon>Saved results</MenuItem>
        <MenuItem component={Link} to={path + "/processing"}><ListItemIcon><FactCheckOutlined /></ListItemIcon>Processing status</MenuItem>
        <Divider />
        <MenuItem component={Link} to={`/search?${query}&mode=semantic`}><ListItemIcon><SearchOutlined /></ListItemIcon>Search collection</MenuItem>
        <MenuItem component={Link} to={`/chat?${query}`}><ListItemIcon><ChatOutlined /></ListItemIcon>Chat</MenuItem>
        <MenuItem component={Link} to={`/research?collection_id=${encodeURIComponent(collectionId)}`}>
          <ListItemIcon><SummarizeOutlined /></ListItemIcon>Write research report
        </MenuItem>
        <Divider />
        <MenuItem onClick={() => {
          update.reset();
          setName(collection.name);
          setColor(collection.color ?? "");
          setDescription(collection.description ?? "");
          setDialog("edit");
        }}><ListItemIcon><EditOutlined /></ListItemIcon>Edit collection</MenuItem>
        <MenuItem component="a" href={`/api${path}/export`}><ListItemIcon><DownloadOutlined /></ListItemIcon>Export collection</MenuItem>
        <MenuItem component={Link} to={recordLink("collections", { id: collectionId })}><ListItemIcon><StorageOutlined /></ListItemIcon>Inspect record</MenuItem>
        <MenuItem sx={{ color: "error.main" }} onClick={() => { remove.reset(); setDialog("delete"); }}>
          <ListItemIcon><DeleteOutline color="error" /></ListItemIcon>Delete collection
        </MenuItem>
      </Menu>

      {dialog === "add" && <AddFilesToCollectionDialog open onClose={close} collectionId={collectionId} />}
      <Dialog open={dialog === "edit"} onClose={close} fullWidth maxWidth="sm">
        <DialogTitle>Edit collection</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <TextField label="Name" value={name} onChange={event => setName(event.target.value)} />
            <TextField label="Description" multiline minRows={3} value={description} onChange={event => setDescription(event.target.value)} />
            <AccentPicker value={color} onChange={setColor} />
            {update.isError && <Alert severity="error">{update.error.message}</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>Cancel</Button>
          <Button variant="contained" disabled={!name.trim() || update.isPending}
            onClick={() => update.mutate({ name: name.trim(), description: description.trim(), color }, { onSuccess: close })}>Save</Button>
        </DialogActions>
      </Dialog>

      <Dialog open={dialog === "delete"} onClose={close} fullWidth maxWidth="xs">
        <DialogTitle>Delete collection?</DialogTitle>
        <DialogContent dividers>
          <Typography>This removes <strong>{collection.name}</strong> and its saved results. The original files stay in your library.</Typography>
          {remove.isError && <Alert severity="error">{remove.error.message}</Alert>}
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>Cancel</Button>
          <Button variant="contained" color="error" disabled={remove.isPending}
            onClick={() => remove.mutate(collectionId, { onSuccess: () => navigate("/collections") })}>Delete</Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
}
