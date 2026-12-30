import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Box, Button, IconButton, Stack, TextField, Tooltip, Typography } from "@mui/material";
import HelpOutline from "@mui/icons-material/HelpOutline";
import { apiJson } from "../../../api/client";
import type { DocumentMetadata } from "../../../api/documentMetadata";
const fields = [
  "descriptive_title",
  "title",
  "author",
  "date",
  "agency",
  "document_type",
] as const;
const label = (name: string) =>
  name.replace(/_/g, " ").replace(/^./, (value) => value.toUpperCase());
type RecordResponse = {
  revision: string | null;
  document_metadata?: DocumentMetadata | null;
};

type MetadataRequest = typeof apiJson;
export function SuggestedMetadata(props: {
  metadata?: DocumentMetadata | null;
  fileId?: string;
  canEdit?: boolean;
  showFields?: boolean;
  request?: MetadataRequest;
  onSaved?: () => void;
}) {
  return <MetadataEditor key={props.fileId ?? "preview"} {...props} />;
}

function MetadataEditor({
  metadata,
  fileId,
  canEdit = true,
  showFields = false,
  request = apiJson,
  onSaved,
}: {
  metadata?: DocumentMetadata | null;
  fileId?: string;
  canEdit?: boolean;
  showFields?: boolean;
  request?: MetadataRequest;
  onSaved?: () => void;
}) {
  const client = useQueryClient();
  const [draft, setDraft] = useState<Record<string, string> | null>(null);
  const [base, setBase] = useState<string | null>(null);
  const record = useQuery({
    queryKey: ["objects", fileId, "metadata"],
    enabled: Boolean(fileId),
    queryFn: () =>
      request<RecordResponse>(
        `/api/objects/${encodeURIComponent(fileId!)}/metadata`,
      ),
  });
  const current = record.data?.document_metadata ?? metadata;
  const save = useMutation({
    mutationFn: () =>
      request<RecordResponse>(
        `/api/objects/${encodeURIComponent(fileId!)}/metadata`,
        { method: "PUT", json: { values: draft, expected_revision: base } },
      ),
    onSuccess: async () => {
      setDraft(null);
      onSaved?.();
      await Promise.all(
        ["objects", "scopes", "topics", "products", "enrichments", "file-previews"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
  });
  if (!current && !fileId && !showFields) return null;
  const populated = fields.filter(name => Boolean(current?.[name]?.value?.trim()));
  return (
    <Stack spacing={1} aria-label="Document metadata">
      <Stack direction="row" justifyContent="space-between" alignItems="center">
        <Typography variant="body2" color="text.secondary">
          {showFields && !fileId ? "Choose a document to see its values." : populated.length
            ? current?.method === "human" ? "Edited metadata" : "Inferred from text"
            : record.isFetching ? "Loading metadata…" : record.isError ? "" : "No document metadata saved."}
        </Typography>
        {fileId && canEdit && !draft ? (
          <Button
            size="small"
            disabled={!record.data}
            onClick={() => {
              setBase(record.data?.revision ?? null);
              setDraft(
                Object.fromEntries(
                  fields.map((name) => [name, current?.[name]?.value ?? ""]),
                ),
              );
            }}
          >
            Edit metadata
          </Button>
        ) : null}
      </Stack>
      {draft ? (
        <>
          {fields.map((name) => (
            <TextField
              key={name}
              size="small"
              label={label(name)}
              value={draft[name]}
              onChange={(event) =>
                setDraft({ ...draft, [name]: event.target.value })
              }
              inputProps={{ maxLength: 240 }}
              helperText={
                name === "descriptive_title"
                  ? "Short content label; may differ from the title printed on the document."
                  : undefined
              }
            />
          ))}
          {record.data && base !== record.data.revision ? (
            <Alert severity="warning">
              Metadata changed. Latest:{" "}
              {fields
                .map(
                  (name) =>
                    `${label(name)}: ${record.data?.document_metadata?.[name]?.value || "—"}`,
                )
                .join(" · ")}{" "}
              <Button onClick={() => setBase(record.data!.revision)}>
                Keep draft over latest
              </Button>
            </Alert>
          ) : null}
          <Stack direction="row" spacing={1}>
            <Button
              variant="contained"
              disabled={save.isPending}
              onClick={() =>
                save.mutate(undefined, {
                  onError: () => {
                    void record.refetch();
                  },
                })
              }
            >
              Save metadata
            </Button>
            <Button onClick={() => setDraft(null)}>Cancel</Button>
          </Stack>
          <Typography variant="caption">
            Blank fields are allowed. Edits are saved separately from file
            properties and AI suggestions.
          </Typography>
        </>
      ) : (
        <Box component="dl" sx={{ m: 0, display: "grid", columnGap: 2, rowGap: 0.75,
          gridTemplateColumns: { xs: "minmax(0, 1fr)", sm: "max-content minmax(0, 1fr)" } }}>
          {(showFields ? fields : populated).map((name) => {
            const field = current?.[name];
            const note = field?.qualifier !== field?.value ? field?.qualifier : null;
            return <Box key={name} sx={{ display: "contents" }}>
              <Typography component="dt" variant="body2" fontWeight={700}>{label(name)}</Typography>
              <Typography component="dd" variant="body2" sx={{ m: 0, overflowWrap: "anywhere" }}>
                {field?.value || "—"}
                {(note || field?.evidence) && <Tooltip describeChild title={<>
                  {note && <div>{note}</div>}
                  {field?.evidence && <div>“{field.evidence}”</div>}
                </>}>
                  <IconButton size="small" aria-label={"About " + label(name)} sx={{ p: 0.25 }}>
                    <HelpOutline sx={{ fontSize: 16 }} />
                  </IconButton>
                </Tooltip>}
              </Typography>
            </Box>;
          })}
        </Box>
      )}
      {save.isError ? (
        <Alert severity="error">
          {save.error instanceof Error
            ? save.error.message
            : "Could not save metadata. Your draft is preserved."}
        </Alert>
      ) : null}
      {record.isError ? (
        <Alert severity="warning">
          Metadata is unavailable.{" "}
          <Button onClick={() => void record.refetch()}>Retry</Button>
        </Alert>
      ) : null}
    </Stack>
  );
}
