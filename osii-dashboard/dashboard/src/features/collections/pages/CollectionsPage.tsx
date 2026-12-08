import {
  Alert,
  Button,
  CircularProgress,
  Grid,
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
    <Stack spacing={2}>
      <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
        <Typography component="h1" variant="h5" fontWeight={700}>Collections</Typography>
        <Button component={Link} to="/tools/collections" size="small" variant="contained">
          Open Collection Builder
        </Button>
      </Stack>
      {isLoading ? (
        <CircularProgress size={24} />
      ) : isError ? (
        <Alert severity="error">
          Failed to load collections.{" "}
          {error instanceof Error ? error.message : ""}
        </Alert>
      ) : collections.length ? (
        <Grid container spacing={1.75}>
          {collections.map((collection) => (
            <Grid item xs={12} sm={6} lg={4} xl={3} key={collection.id}>
              <CollectionCard collection={collection} />
            </Grid>
          ))}
        </Grid>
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
