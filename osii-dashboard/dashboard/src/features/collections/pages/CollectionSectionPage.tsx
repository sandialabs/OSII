import { useEffect } from "react";
import { Alert, LinearProgress, Stack, Typography } from "@mui/material";
import { useParams } from "react-router-dom";
import { useBrowsingScope } from "../../../app/providers/BrowsingScopeProvider";
import { CollectionHeader } from "../components/CollectionHeader";
import { useCollection } from "../../../hooks/useCollections";
import { ScopeWikiPanel } from "../../files/components/ScopeWikiPanel";
import { ScopeOverviewPanel } from "../../../components/discovery/ScopeOverviewPanel";
import { ScopeEnrichmentsPanel } from "../../files/components/ScopeEnrichmentsPanel";
import { CollectionProcessingStatus } from "../components/CollectionProcessingStatus";
import { ToolActionPanel } from "../../files/components/ToolActionPanel";

const titles = {
  wikis: "Wikis",
  overview: "Collection overview",
  results: "Saved results",
  processing: "Processing status",
};

export function CollectionSectionPage({ section }: { section: keyof typeof titles }) {
  const { collectionId = "" } = useParams();
  const collection = useCollection(collectionId, Boolean(collectionId));
  const { setCollectionScope } = useBrowsingScope();
  const record = collection.data?.collection;
  const scope = { scope_type: "collection", collection_id: collectionId } as const;

  useEffect(() => {
    if (record) setCollectionScope(record.id, record.name);
  }, [record, setCollectionScope]);

  return (
    <Stack spacing={1.5}>
      <CollectionHeader collection={record} section={titles[section]} />
      {collection.isLoading ? <LinearProgress aria-label="Loading collection" />
        : collection.isError ? <Alert severity="error">Could not load collection. {collection.error.message}</Alert>
        : !record ? <Alert severity="info">Collection not found.</Alert>
        : section === "wikis" ? <ScopeWikiPanel scope={scope} title={record.name} />
        : section === "overview" ? <ScopeOverviewPanel scope={scope} />
        : section === "processing" ? <CollectionProcessingStatus key={collectionId} collectionId={collectionId} />
        : <>
          <ScopeEnrichmentsPanel scope={scope} embedded showActions={false} />
          <Typography variant="subtitle1" component="h2" fontWeight={700}>Run a collection tool</Typography>
          <ToolActionPanel scope={scope} />
        </>}
    </Stack>
  );
}
