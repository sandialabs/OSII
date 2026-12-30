import { ToolTitle } from "../../../components/workbench/ToolWorkspace";
import { useMemo, useRef } from "react";
import {
  Alert,
  Button,
  LinearProgress,
  Stack,
  Typography,
} from "@mui/material";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import type { ScopeDescribeRequest } from "../../../api/types";
import { ScopePicker } from "../../../components/discovery/ScopePicker";
import { scopeKey } from "../../../components/discovery/sources";
import { ToolHistory, useRecentView } from "../../../components/discovery/ToolHistory";
import {
  createCollection,
  addCollectionMembers,
} from "../../../api/collections";
import { useCollections } from "../../../hooks/useCollections";
import { buildFileRoute, SEARCH_INDEX_PATH } from "../../../utils/routes";
import { SuggestedMetadata } from "../../files/components/SuggestedMetadata";
import { TopicExplorerPanel } from "../components/TopicExplorerPanel";
import { useRelatedDocuments, useTopicMap } from "../useTopics";

export function TopicExplorerPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const pending = useRef<{ key: string; id: string } | null>(null);
  const scope = useMemo<ScopeDescribeRequest>(() => {
    const collection = params.get("collection_id"),
      folder = params.get("folder_id");
    return collection
      ? { scope_type: "collection", collection_id: collection }
      : folder
        ? { scope_type: "folder", folder_id: folder }
        : { scope_type: "root" };
  }, [params]);
  const selectedId = params.get("file_id") ?? "";
  const collections = useCollections();
  const map = useTopicMap(scope);
  const related = useRelatedDocuments(scope, selectedId, map.data?.index.id);
  useRecentView("topics", map.data && {
    title: selectedId ? map.data.points.find(point => point.file_id === selectedId)?.filename || "Related files" : "Topic map",
    source: scopeKey(scope), to: "/topics?" + params,
    detail: map.data.shown_count.toLocaleString() + " files",
  });
  const changed = async () => {
    await client.invalidateQueries({ queryKey: ["collections"] });
  };
  return (
    <Stack spacing={1.25} sx={{ minWidth: 0, width: "100%", maxWidth: 1220, mx: "auto", overflowWrap: "anywhere" }}>
      <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
        <ToolTitle title="Explore Topics" icon="topics" help="Each dot is a file. Nearby dots suggest similar content. Select a file to compare it with related files, or circle a group to save it as a collection. Only mapped files are searchable here." />
        <ScopePicker label="Explore" value={scope} allowedTypes={["root", "collection", "folder"]}
          onChange={next => setParams(next.scope_type === "collection" ? { collection_id: next.collection_id }
            : next.scope_type === "folder" ? { folder_id: next.folder_id } : {})} />
        <ToolHistory tool="topics" />
        <Button size="small" color="secondary" sx={{ ml: "auto", textTransform: "none" }} disabled={map.isFetching} onClick={() => void map.refetch()}>
          Refresh map
        </Button>
      </Stack>
      {map.isFetching && <LinearProgress aria-label="Loading embedding map" />}
      {map.isError && <Alert severity="warning">{map.error.message} <Button component={Link} to={SEARCH_INDEX_PATH}>Search index</Button></Alert>}
      {map.data && !map.isError && (
        <>
          <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap" color="text.secondary">
            <Typography variant="body2">
              {map.data.indexed_count === 1 ? "1 indexed file mapped" :
                `${map.data.shown_count} of ${map.data.indexed_count} indexed documents mapped`}
            </Typography>
            <Typography variant="body2">
              {map.data.unindexed_count} unindexed · {map.data.stale_count} stale
            </Typography>
            <Button component={Link} to={SEARCH_INDEX_PATH} size="small" color="secondary" sx={{ py: 0, textTransform: "none" }}>
              Search index
            </Button>
          </Stack>
          {map.data.shown_count < map.data.indexed_count && (
            <Alert severity="info">
              The map displays a stable subset of {map.data.shown_count}{" "}
              documents. Choose a smaller folder or collection to explore the
              rest. Graphical selection and search operate on this displayed
              subset.
            </Alert>
          )}
          {!map.data.index.semantic && map.data.points.length > 1 && (
            <Alert severity="info">
              These are lexical or unverified embeddings. Nearby documents may
              share words rather than meaning.
            </Alert>
          )}
          {map.data.points.length ? (
            <TopicExplorerPanel
              key={`${JSON.stringify(scope)}:${map.data.index.id}`}
              map={map.data}
              related={related.data}
              focusedId={selectedId}
              onFocus={(id) => {
                const next = new URLSearchParams(params);
                if (id) next.set("file_id", id);
                else next.delete("file_id");
                setParams(next);
              }}
              onOpen={(id) => navigate(buildFileRoute({ fileId: id }))}
              renderMetadata={(document) => (
                <SuggestedMetadata
                  fileId={document.file_id}
                  metadata={document.document_metadata}
                />
              )}
              collections={{
                collections: (collections.data?.collections ?? []).map((c) => ({
                  id: c.id,
                  name: c.name,
                })),
                create: async (name, ids) => {
                  const key = JSON.stringify([name, [...ids].sort()]);
                  let id =
                    pending.current?.key === key ? pending.current.id : "";
                  if (!id) {
                    const response = await createCollection({ name });
                    if (!response.collection?.id)
                      throw Error(
                        "Collection could not be created. Check its name.",
                      );
                    id = response.collection.id;
                    pending.current = { key, id };
                  }
                  await addCollectionMembers(id, { file_ids: ids });
                  pending.current = null;
                  await changed();
                },
                add: async (id, ids) => {
                  await addCollectionMembers(id, { file_ids: ids });
                  await changed();
                },
              }}
            />
          ) : (
            <Alert severity="info">
              No files in this scope have current embeddings. Choose another
              source or open Search index to index the library.
            </Alert>
          )}
          {related.isFetching && selectedId && (
            <LinearProgress aria-label="Finding related documents" />
          )}
          {related.isError && (
            <Alert severity="warning">{related.error.message}</Alert>
          )}
          {map.data.points.length > 1 && <details>
            <summary>Index and projection details</summary>
            <Typography variant="caption">
              {map.data.index.model} · {map.data.index.dimensions} dimensions ·
              PCA retains {(map.data.explained_variance * 100).toFixed(1)}% of
              variance. Related ranking uses full document vectors; visual
              neighborhoods are approximate. Viewing and selection do not make
              model calls.
            </Typography>
          </details>}
        </>
      )}
    </Stack>
  );
}
