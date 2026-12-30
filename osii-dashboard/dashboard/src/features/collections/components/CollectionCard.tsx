import { useSaveList } from "../../../components/ListHistory";
import { Box, Card, CardActionArea, LinearProgress, Stack, Typography } from "@mui/material";
import ChevronRightOutlined from "@mui/icons-material/ChevronRightOutlined";
import { Link, useNavigate } from "react-router-dom";

import type { CollectionResource } from "../../../api/types";
import { useCollectionMembers } from "../../../hooks/useCollections";
import { useObjectSummariesByIds } from "../../../hooks/useObjectSummariesByIds";
import { buildCollectionRoute } from "../../../utils/routes";
import { CollectionPreviewStrip } from "./CollectionPreviewStrip";

export function CollectionCard({ collection }: { collection: CollectionResource }) {
  const navigate = useNavigate();
  const save = useSaveList();
  const path = buildCollectionRoute(collection.id);
  const count = collection.document_count;
  const members = useCollectionMembers(collection.id, count > 0);
  const previewIds = (members.data?.file_ids ?? []).slice(0, 4);
  const previews = useObjectSummariesByIds(previewIds);

  return (
    <Card variant="outlined" sx={{ minWidth: 0, borderLeft: 3, borderLeftColor: collection.color || "#6850a4" }}>
      <CardActionArea component={Link} to={path} data-list-item={collection.id}
        onClick={event => {
          if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          navigate(path, { state: { overview: save(collection.id) } });
        }}
        sx={{ height: "100%", p: 1.5, display: "flex", flexDirection: "column", alignItems: "stretch", gap: 1 }}>
        <Stack direction="row" alignItems="center" gap={1}>
          <Typography fontWeight={700} sx={{ flex: 1, overflowWrap: "anywhere" }}>{collection.name}</Typography>
          <Typography variant="body2" color="text.secondary" noWrap>
            {count.toLocaleString()} {count === 1 ? "file" : "files"}
          </Typography>
          <ChevronRightOutlined fontSize="small" color="action" />
        </Stack>
        {collection.description && (
          <Typography variant="body2" color="text.secondary" sx={{
            display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden", overflowWrap: "anywhere",
          }}>{collection.description}</Typography>
        )}
        {count > 0 && <Box sx={{ mt: "auto" }}>
          {members.isLoading || previews.isLoading ? <LinearProgress aria-label="Loading previews" />
            : members.isError || previews.isError ? <Typography variant="caption">Previews unavailable</Typography>
            : <CollectionPreviewStrip files={previews.data?.summaries ?? []} totalCount={count} />}
        </Box>}
      </CardActionArea>
    </Card>
  );
}
