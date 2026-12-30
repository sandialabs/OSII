import { useEffect, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Button,
  MenuItem,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography,
} from "@mui/material";
import { Link } from "react-router-dom";
import { buildRunRoute } from "../../../utils/routes";
import { apiJson } from "../../../api/client";
import type { ScopeDescribeRequest } from "../../../api/types";
import { citationMarkdown } from "../../../domain/citations";
import { MathpixText } from "../../../components/text/MathpixText";
import { EnrichmentArtifactView } from "./EnrichmentArtifactView";

type ModelTarget = { model: string; alias: string; endpoint_type: string };
type Revision = {
  id: string;
  origin: string;
  created_at: string | null;
  data: unknown;
  parent?: string;
  provenance?: {
    operation?: string;
    tool?: string;
    version?: string;
    input_product?: { title: string; filename: string; revision: string };
    run_id?: string;
    model_targets?: Record<string, ModelTarget>;
    system_prompt?: string;
    config?: Record<string, unknown>;
  };
};
function GenerationDetails({ revision }: { revision?: Revision }) {
  const info = revision?.provenance;
  if (revision?.origin !== "generated" || !info?.system_prompt) return null;
  const chat = info.model_targets?.chat;
  return <Typography component="details" variant="body2" sx={{ overflowWrap: "anywhere" }}>
    <summary style={{ cursor: "pointer" }}><strong>How this was made</strong>{chat && ` · ${chat.model}`}</summary>
    <Stack spacing={0.5} sx={{ pt: 1 }}>
      <span>{info.tool} v{info.version}
        {info.run_id && <> · <Link to={buildRunRoute(info.run_id)}>View run</Link></>}</span>
      {Object.entries(info.model_targets ?? {}).map(([key, target]) =>
        <span key={key}><strong>{key}</strong> {target.model} · {target.alias} ({target.endpoint_type})</span>)}
      {info.config && <Typography variant="body2" component="pre" sx={{ whiteSpace: "pre-wrap" }}>
        {JSON.stringify(info.config, null, 2)}
      </Typography>}
      <strong>Model instructions</strong>
      <span style={{ whiteSpace: "pre-wrap" }}>{info.system_prompt}</span>
    </Stack>
  </Typography>;
}

type History = {
  permissions?: { edit: boolean };
  library_id: string;
  current: string;
  input_state?: string;
  data: unknown;
  revisions: Revision[];
};
const asText = (data: unknown) =>
  data &&
  typeof data === "object" &&
  "artifact_type" in data &&
  data.artifact_type === "text" &&
  "text" in data &&
  typeof data.text === "string"
    ? data.text
    : null;

function Editor({
  history,
  address,
  summaryFileId,
}: {
  history: History;
  address: { scope: ScopeDescribeRequest; family: string; filename: string };
  summaryFileId?: string;
}) {
  const client = useQueryClient();
  const draftKey = `osii:product-draft:${history.library_id}:${JSON.stringify(address)}`;
  const [tab, setTab] = useState("read");
  const [draft, setDraft] = useState<{ value: string; base: string } | null>(
    () => {
      try {
        const saved = JSON.parse(localStorage.getItem(draftKey) ?? "null");
        return saved &&
          typeof saved.value === "string" &&
          typeof saved.base === "string"
          ? saved
          : null;
      } catch {
        return null;
      }
    },
  );
  const [storageError, setStorageError] = useState(false);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const dataRecord =
    history.data && typeof history.data === "object"
      ? (history.data as Record<string, unknown>)
      : {};
  const wiki =
    dataRecord.artifact_type === "wiki_markdown" &&
    typeof dataRecord.markdown === "string";
  const text = wiki ? (dataRecord.markdown as string) : asText(history.data);
  const save = useMutation({
    mutationFn: (change: Record<string, unknown>) =>
      apiJson<History>("/api/products/revisions", {
        method: "PUT",
        json: { ...address, ...change },
      }),
    onSuccess: async (_, change) => {
      if ("data" in change) {
        setDraft(null);
        try {
          localStorage.removeItem(draftKey);
        } catch {
          setStorageError(true);
        }
      }
      setTab("read");
      await Promise.all([
        client.invalidateQueries({ queryKey: ["products"] }),
        client.invalidateQueries({ queryKey: ["enrichments"] }),
        client.invalidateQueries({ queryKey: ["objects"] }),
        client.invalidateQueries({ queryKey: ["scopes"] }),
        client.invalidateQueries({ queryKey: ["topics"] }),
      ]);
    },
  });
  useEffect(() => {
    if (draft) {
      try {
        localStorage.setItem(draftKey, JSON.stringify(draft));
      } catch {
        setStorageError(true);
      }
    }
  }, [draft, draftKey]);
  const edit = () => {
    if (!draft)
      setDraft({
        value: text ?? JSON.stringify(history.data, null, 2),
        base: history.current,
      });
    setTab("edit");
  };
  const render = (data: unknown) => {
    const plain = asText(data);
    if (plain === null) return <EnrichmentArtifactView data={data}
      source={source && revision?.origin === "generated" ? { ...source, scope: address.scope } : undefined} />;
    if (address.family !== "synthesis") return <MathpixText text={plain} />;
    return <MathpixText text={citationMarkdown(plain, summaryFileId ? [{ file_id: summaryFileId }] : [])} />;
  };
  const candidate = history.revisions.find((item) => item.id === selected);
  const revision = tab === "history" ? candidate : history.revisions.find(item => item.id === history.current);
  const source = revision?.provenance?.input_product;
  const generatedCandidate = history.revisions.some(
    (item) =>
      item.id !== history.current &&
      item.origin === "generated" &&
      item.parent === history.current,
  );
  return (
    <Stack spacing={1.5}>
      <Tabs
        value={tab}
        onChange={(_, value: string) =>
          value === "edit" ? edit() : setTab(value)
        }
        aria-label="Product views"
      >
        <Tab value="read" label="Read" />
        <Tab value="edit" label={draft ? "Resume draft" : "Edit"} disabled={history.permissions?.edit === false || dataRecord.artifact_type === "scope_batch_run"} />
        <Tab value="history" label={`History (${history.revisions.length})`} />
      </Tabs>
      {tab !== "edit" && <GenerationDetails key={revision?.id} revision={revision} />}
      {source && <Typography variant="caption" color="text.secondary" title={source.filename + " · " + source.revision}>
        <strong>Source</strong> {source.title} · revision {source.revision.slice(0, 10)} · {revision?.provenance?.tool}
      </Typography>}
      {revision?.provenance?.system_prompt && tab === "read" && history.input_state === "stale" &&
        <Alert severity="warning">Source text or membership has changed since this run.</Alert>}
      {source && tab === "read" && history.input_state === "stale" &&
        <Alert severity="warning">The source table has changed since this analysis.</Alert>}
      {generatedCandidate ? (
        <Alert severity="info">
          A generated version is saved in History. Your edits remain current.
        </Alert>
      ) : null}
      {tab === "read" ? render(history.data) : null}
      {tab === "edit" && draft ? (
        <>
          <TextField
            fullWidth
            multiline
            minRows={12}
            maxRows={32}
            label={text !== null ? "Text / Mathpix Markdown" : "Product JSON"}
            value={draft.value}
            onChange={(event) =>
              setDraft({ ...draft, value: event.target.value })
            }
            inputProps={{ style: { fontFamily: "monospace" } }}
          />
          {draft.base !== history.current ? (
            <Alert severity="warning">
              This product changed. Compare the latest revision before rebasing
              your draft.{" "}
              <Button
                onClick={() => setDraft({ ...draft, base: history.current })}
              >
                Use latest as base
              </Button>
            </Alert>
          ) : null}
          <Stack direction="row" spacing={1}>
            <Button
              variant="contained"
              disabled={save.isPending || draft.base !== history.current}
              onClick={() => {
                try {
                  const data =
                    text !== null
                      ? {
                          ...dataRecord,
                          [wiki ? "markdown" : "text"]: draft.value,
                        }
                      : JSON.parse(draft.value);
                  setError("");
                  save.mutate({ data, expected_revision: draft.base });
                } catch {
                  setError("Fix the JSON syntax before saving.");
                }
              }}
            >
              Save revision
            </Button>
            <Button onClick={() => setTab("read")}>Keep draft</Button>
            <Button
              color="error"
              onClick={() => {
                setDraft(null);
                try {
                  localStorage.removeItem(draftKey);
                } catch {
                  setStorageError(true);
                }
                setTab("read");
              }}
            >
              Discard draft
            </Button>
          </Stack>
          <Typography variant="caption">
            {storageError
              ? "Browser storage is full. Keep this page open until saved."
              : "Draft saved on this device. Changes retain the generated original and require citation review."}
          </Typography>
        </>
      ) : null}
      {tab === "history" ? (
        <>
          <TextField
            select
            size="small"
            label="Revision"
            value={selected}
            onChange={(event) => setSelected(event.target.value)}
          >
            {[...history.revisions].reverse().map((item) => (
              <MenuItem key={item.id} value={item.id}>
                {item.origin} ·{" "}
                {item.created_at
                  ? new Date(item.created_at).toLocaleString()
                  : "Original"}
                {item.id === history.current ? " · Current" : ""}
              </MenuItem>
            ))}
          </TextField>
          {candidate ? (
            <>
              <Typography fontWeight={700}>Selected revision</Typography>
              {render(candidate.data)}
              {candidate.id !== history.current && history.permissions?.edit !== false ? (
                <Button
                  onClick={() =>
                    save.mutate({
                      revision: candidate.id,
                      expected_revision: history.current,
                    })
                  }
                >
                  Use this revision
                </Button>
              ) : null}
            </>
          ) : null}
        </>
      ) : null}
      {error || save.isError ? (
        <Alert severity="error">
          {error ||
            (save.error instanceof Error
              ? save.error.message
              : "Could not save. Your draft is preserved.")}
        </Alert>
      ) : null}
    </Stack>
  );
}

export function DerivedProductEditor({
  scope,
  filename,
  family = "enrichment",
  preview,
}: {
  scope: ScopeDescribeRequest;
  filename: string;
  family?: "enrichment" | "synthesis";
  preview?: (data: unknown) => ReactNode;
}) {
  const address = { scope, filename, family };
  const history = useQuery({
    queryKey: ["products", "revisions", address],
    queryFn: () =>
      apiJson<History>("/api/products/revisions", {
        method: "POST",
        json: address,
      }),
  });
  if (history.isError)
    return (
      <Alert severity="warning">
        This product could not be loaded.{" "}
        <Button onClick={() => void history.refetch()}>Retry</Button>
      </Alert>
    );
  if (!history.data) return <Typography>Loading saved product…</Typography>;
  if (preview) return <>{preview(history.data.data)}</>;
  return (
    <Editor
      key={`${history.data.library_id}:${JSON.stringify(address)}`}
      history={history.data}
      address={address}
      summaryFileId={scope.scope_type === "object" ? scope.file_id : undefined}
    />
  );
}
