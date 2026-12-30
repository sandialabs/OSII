import { ListHistory } from "../../../components/ListHistory";
import { ProgressiveList } from "../../../components/MoreRows";
import {
  Alert,
  Button,
  CircularProgress,
  Box,
  Stack,
  Typography,
} from "@mui/material";
import { Link } from "react-router-dom";
import { useCollections } from "../../../hooks/useCollections";
import { CollectionCard } from "../components/CollectionCard";

export function CollectionsPage() {
  const { data, isLoading, isError, error } = useCollections();
  const collections = data?.collections ?? [];
  return (
    <Stack spacing={1.5}>
      <Stack component="header" gap={0.5}>
        <Stack direction="row" alignItems="center" justifyContent="space-between" flexWrap="wrap" gap={1}>
          <Typography component="h1" variant="h5" fontWeight={700}>Collections</Typography>
          <Button component={Link} to="/tools/collections" size="small" variant="contained" sx={{ textTransform: "none" }}>
            Open Collection Builder
          </Button>
        </Stack>
        <Typography variant="body2" color="text.secondary">
          A collection groups files from your library without moving them. Search or ask questions about just those files.
        </Typography>
      </Stack>
      {isLoading ? (
        <CircularProgress size={24} />
      ) : isError ? (
        <Alert severity="error">
          Failed to load collections.{" "}
          {error instanceof Error ? error.message : ""}
        </Alert>
      ) : collections.length ? (
        <ListHistory>
          <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: "repeat(auto-fill, minmax(min(320px, 100%), 1fr))" }}>
            <ProgressiveList items={collections} render={(collection) => (
              <CollectionCard key={collection.id} collection={collection} />
            )} />
          </Box>
        </ListHistory>
      ) : (
        <Stack spacing={1}>
          <Typography color="text.secondary">
            No collections yet.
          </Typography>
          <Button
            component={Link}
            to="/tools/collections?source=suggestions"
            size="small"
            sx={{ alignSelf: "start" }}
          >
            Suggested collections
          </Button>
        </Stack>
      )}
    </Stack>
  );
}
