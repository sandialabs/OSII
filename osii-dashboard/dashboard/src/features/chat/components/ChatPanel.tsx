// src/features/chat/components/ChatPanel.tsx
import { useEffect, useMemo, useRef, useState } from "react";
import { sourceLabel } from "../../../domain/citations";
import { useMutation, useQuery } from "@tanstack/react-query";
import { compareRag, getRagProfiles } from "../../../api/chat";
import { RagProfileControls, RagRunDetails, RagComparisonPanel } from "./RagExperiments";
import type { RagComparison, RagTrace } from "../types";
import {
  Alert,
  Box,
  Button,
  Card,
  CardActionArea,
  CardContent,
  Chip,
  CircularProgress,
  Divider,
  Link,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import SendOutlinedIcon from "@mui/icons-material/SendOutlined";
import OpenInNewOutlinedIcon from "@mui/icons-material/OpenInNewOutlined";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import PictureAsPdfOutlinedIcon from "@mui/icons-material/PictureAsPdfOutlined";
import { useNavigate } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";

import { useChat } from "../../../hooks/useChat";
import { usePdfThumbnail } from "../../../hooks/usePdfThumbnail";
import { useCollection } from "../../../hooks/useCollections";
import { getObjectSourceUrl } from "../../../api/source";
import type {
  ChatCitation,
  ChatMessage,
  ScopeDescribeRequest,
} from "../../../api/types";
import { buildCollectionRoute, buildFileRoute } from "../../../utils/routes";
import { RecentActivity } from "../../../components/discovery/RecentActivity";
import { ScopeSuggestions } from "../../../components/discovery/ScopeSuggestions";
import { useActivityHistory } from "../../../hooks/useActivityHistory";

type ChatPanelProps = {
  scope: ScopeDescribeRequest;
};

type DisplayChatMessage = ChatMessage & {
  citations?: ChatCitation[];
  provider?: string;
  fallbackUsed?: boolean;
  model?: string | null;
  experiment?: RagTrace | null;
};

function scopeLabel(scope: ScopeDescribeRequest): string {
  if (scope.scope_type === "root") return "Root";
  if (scope.scope_type === "folder") return "Folder";
  if (scope.scope_type === "collection") return "Collection";
  return "File";
}

function prepareAnswerMarkdown(text: string): string {
  return text.replace(/【(\d+)†L\d+(?:-L?\d+)?】/g, (_match, sourceNumber) => {
    return ` [${sourceNumber}](citation:${sourceNumber})`;
  });
}

function getCitationForMarker(
  marker: string,
  citations: ChatCitation[] | undefined,
): ChatCitation | null {
  const index = Number(marker) - 1;

  if (!citations || !Number.isInteger(index) || index < 0) {
    return null;
  }

  return citations[index] ?? null;
}

function CitationThumbnail({
  fileId,
  filename,
}: {
  fileId: string;
  filename: string;
}) {
  const lower = filename.toLowerCase();
  const isPdf = lower.endsWith(".pdf");
  const sourceUrl = isPdf ? getObjectSourceUrl(fileId) : null;
  const { thumbnailUrl } = usePdfThumbnail(sourceUrl, Boolean(sourceUrl));

  if (thumbnailUrl) {
    return (
      <img
        src={thumbnailUrl}
        alt={`${filename} thumbnail`}
        style={{
          width: 84,
          height: 84,
          objectFit: "cover",
          borderRadius: 8,
          border: "1px solid rgba(15,23,42,0.12)",
          display: "block",
          flexShrink: 0,
        }}
      />
    );
  }

  return (
    <Box
      sx={{
        width: 84,
        height: 84,
        borderRadius: 1.25,
        border: (theme) => `1px solid ${theme.palette.divider}`,
        backgroundColor: "background.paper",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        flexShrink: 0,
      }}
    >
      {isPdf ? (
        <PictureAsPdfOutlinedIcon color="error" />
      ) : (
        <DescriptionOutlinedIcon color="action" />
      )}
    </Box>
  );
}

export function ChatPanel({ scope }: ChatPanelProps) {
  const navigate = useNavigate();
  const chatMutation = useChat();
  const recentPrompts = useActivityHistory("chat_prompt");

  const [profileId, setProfileId] = useState("default");
  const [comparisonIds, setComparisonIds] = useState(["lexical-v1", "hybrid-v1"]);
  const [comparison, setComparison] = useState<RagComparison | null>(null);
  const [comparisonError, setComparisonError] = useState("");
  const profilesQuery = useQuery({ queryKey: ["rag-profiles"], queryFn: getRagProfiles });
  const comparisonMutation = useMutation({ mutationFn: compareRag });
  const epoch = useRef(0);
  const scopeKey = JSON.stringify(scope);
  const busy = chatMutation.isPending || comparisonMutation.isPending;

  useEffect(() => {
    epoch.current += 1;
    setHistory([]); setComparison(null); setComparisonError("");
    chatMutation.reset(); comparisonMutation.reset();
    return () => { epoch.current += 1; };
  }, [scopeKey]);

  const [input, setInput] = useState("");
  const [history, setHistory] = useState<DisplayChatMessage[]>([]);
  const conversation = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const pane = conversation.current;
    if (pane) pane.scrollTop = pane.scrollHeight;
  }, [history, chatMutation.isPending]);

  const collectionQuery = useCollection(
    scope.scope_type === "collection" ? scope.collection_id : "",
    scope.scope_type === "collection",
  );

  const handleSend = async () => {
    const query = input.trim();
    if (!query) return;
    recentPrompts.add({ text: query, scope });

    const requestHistory = boundedHistory();
    const requestEpoch = epoch.current;

    const nextHistory: DisplayChatMessage[] = [
      ...history,
      { role: "user", content: query },
    ];

    setHistory(nextHistory);
    setInput("");

    try {
      const response = await chatMutation.mutateAsync({
        query,
        scope,
        history: requestHistory,
        profile_id: profileId,
      });
      if (requestEpoch !== epoch.current) return;
      setHistory([
        ...nextHistory,
        {
          role: "assistant",
          content: response.answer,
          citations: response.citations,
          provider: response.provider,
          fallbackUsed: response.fallback_used,
          model: response.model,
          experiment: response.experiment,
        },
      ]);
    } catch (error) {
      if (requestEpoch !== epoch.current) return;
      setHistory([
        ...nextHistory,
        {
          role: "assistant",
          content:
            error instanceof Error
              ? `Chat request failed: ${error.message}`
              : "Chat request failed.",
        },
      ]);
    }
  };

  function boundedHistory(): ChatMessage[] {
    const turns = history.map(({ role, content }) => ({ role, content })).slice(-12);
    while (turns.reduce((sum, turn) => sum + turn.content.length, 0) > 12000) turns.shift();
    return turns;
  }

  const handleCompare = async () => {
    const requestEpoch = epoch.current;
    setComparison(null); setComparisonError("");
    try {
      const result = await comparisonMutation.mutateAsync({ query: input.trim(), scope,
        history: boundedHistory(), profile_ids: comparisonIds });
      if (requestEpoch === epoch.current) setComparison(result);
    } catch (error) {
      if (requestEpoch === epoch.current) setComparisonError((error as Error).message);
    }
  };

  const downloadComparison = () => {
    if (!comparison) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(comparison, null, 2)], { type: "application/json" }));
    const link = document.createElement("a"); link.href = url; link.download = "osii-rag-comparison.json"; link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  };

  const latestAssistantMessage = [...history]
    .reverse()
    .find((message) => message.role === "assistant" && message.citations?.length);

  const latestCitations = latestAssistantMessage?.citations ?? chatMutation.data?.citations ?? [];

  const scopeDisplay = useMemo(() => {
    if (scope.scope_type === "root") {
      return {
        label: "Root",
        value: "All files",
        href: null as string | null,
      };
    }

    if (scope.scope_type === "folder") {
      return {
        label: "Folder",
        value: scope.folder_id,
        href: null as string | null,
      };
    }

    if (scope.scope_type === "collection") {
      return {
        label: "Collection",
        value: collectionQuery.data?.collection.name ?? scope.collection_id,
        href: buildCollectionRoute(scope.collection_id),
      };
    }

    return {
      label: "File",
      value: scope.file_id,
      href: null as string | null,
    };
  }, [scope, collectionQuery.data?.collection.name]);

  return (
    <Stack spacing={2.25}>
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
        <Chip label={scopeDisplay.label} size="small" color="primary" variant="outlined" />
        {scopeDisplay.href ? (
          <Link
            component="button"
            type="button"
            underline="hover"
            color="text.secondary"
            onClick={() => navigate(scopeDisplay.href!)}
            sx={{ fontSize: "0.8rem" }}
          >
            {scopeDisplay.value}
          </Link>
        ) : (
          <Typography variant="caption" color="text.secondary">
            {scopeDisplay.value}
          </Typography>
        )}
      </Stack>

      <Box component="details">
        <Box component="summary" sx={{ cursor: "pointer", fontSize: "0.875rem", fontWeight: 650 }}>Chat options</Box>
        <Stack spacing={1} sx={{ pt: 1, maxHeight: 320, overflow: "auto" }}>
          {profilesQuery.data && <RagProfileControls catalog={profilesQuery.data} selected={profileId}
            onSelect={value => { epoch.current += 1; setProfileId(value); setHistory([]); setComparison(null); setComparisonError(""); chatMutation.reset(); }}
            comparison={comparisonIds} onComparison={setComparisonIds} busy={busy}
            onCompare={() => void handleCompare()} canCompare={Boolean(input.trim())} />}
          {profilesQuery.error && <Alert severity="info">RAG experiment controls are unavailable: {profilesQuery.error.message}</Alert>}
          {comparisonMutation.isPending && <Typography>Comparing selected modes…</Typography>}
          {comparisonError && <Alert severity="error">{comparisonError}</Alert>}
          {comparison && profilesQuery.data && <RagComparisonPanel value={comparison} catalog={profilesQuery.data} onDownload={downloadComparison} />}
          <ScopeSuggestions scope={scope} mode="questions" onSelect={setInput} />
          <RecentActivity
            kind="chat_prompt"
            entries={recentPrompts.entries}
            onSelect={(entry) => setInput(entry.text)}
            onDelete={recentPrompts.remove}
            onClear={recentPrompts.clear}
          />
        </Stack>
      </Box>

      <Box ref={conversation} role="log" aria-label="Conversation" tabIndex={0}
        sx={{ minHeight: 120, maxHeight: "min(55dvh, 700px)", overflowY: "auto", overflowWrap: "anywhere" }}>
        {history.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            Ask a question about these files.
          </Typography>
        ) : (
          <Stack spacing={1.5}>
            {history.map((message, index) => (
              <Card key={`${message.role}-${index}`} variant="outlined">
                <CardContent sx={{ py: 1.25 }}>
                  <Stack spacing={0.75}>
                    <Typography variant="caption" color="text.secondary">
                      {message.role === "user" ? "You" : `Assistant · ${message.provider ?? "unknown provider"}${message.fallbackUsed ? " (fallback)" : ""}`}
                    </Typography>

                    {message.experiment && <RagRunDetails trace={message.experiment} />}
                    {message.role === "assistant" ? (
                      <Box
                        sx={{
                          "& p": { mt: 0, mb: 1.1 },
                          "& ul, & ol": { pl: 3, my: 1 },
                          "& li": { mb: 0.5 },
                          "& pre": {
                            overflowX: "auto",
                            p: 1,
                            borderRadius: 1,
                            backgroundColor: "rgba(15,23,42,0.04)",
                          },
                          "& code": {
                            fontFamily: 'Consolas, "Courier New", monospace',
                          },
                          "& a": {
                            color: "primary.main",
                            fontWeight: 700,
                            textDecoration: "none",
                          },
                        }}
                      >
                        <ReactMarkdown
                          remarkPlugins={[remarkGfm, remarkMath]}
                          rehypePlugins={[rehypeKatex]}
                          components={{
                            a: (props) => {
                              const href = String(props.href ?? "");

                              if (href.startsWith("citation:")) {
                                const marker = href.replace("citation:", "");
                                const citation = getCitationForMarker(marker, message.citations);

                                return (
                                  <Box
                                    component="button"
                                    type="button"
                                    onClick={() => {
                                      if (!citation) return;

                                      navigate(
                                        buildFileRoute({
                                          fileId: citation.file_id,
                                          charStart: citation.char_start,
                                          charEnd: citation.char_end,
                                          page: citation.page,
                                          segmentId: citation.segment_id,
                                        }),
                                      );
                                    }}
                                    title={sourceLabel(Number(marker), citation?.filename, citation?.source_relpath)}
                                    sx={{
                                      border: "1px solid rgba(20,184,166,0.35)",
                                      backgroundColor: citation
                                        ? "rgba(20,184,166,0.10)"
                                        : "rgba(15,23,42,0.06)",
                                      color: "primary.main",
                                      borderRadius: 999,
                                      px: 0.65,
                                      py: 0.05,
                                      mx: 0.15,
                                      fontSize: "0.72rem",
                                      fontWeight: 700,
                                      cursor: citation ? "pointer" : "default",
                                    }}
                                  >
                                    {marker}
                                  </Box>
                                );
                              }

                              return (
                                <a
                                  href={href}
                                  target="_blank"
                                  rel="noreferrer"
                                >
                                  {props.children}
                                </a>
                              );
                            },
                          }}
                        >
                          {prepareAnswerMarkdown(message.content)}
                        </ReactMarkdown>
                      </Box>
                    ) : (
                      <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>
                        {message.content}
                      </Typography>
                    )}
                  </Stack>
                </CardContent>
              </Card>
            ))}
          </Stack>
        )}

        {chatMutation.isPending ? (
          <Stack direction="row" spacing={1} alignItems="center">
            <CircularProgress size={18} />
            <Typography variant="body2">Generating answer…</Typography>
          </Stack>
        ) : null}

      </Box>

      <Stack component="form" direction="row" gap={1} alignItems="flex-end" onSubmit={event => {
        event.preventDefault();
        if (!busy) void handleSend();
      }}>
        <TextField fullWidth multiline minRows={1} maxRows={5} size="small"
          inputProps={{ maxLength: 4000 }} label="Question" value={input}
          onChange={event => setInput(event.target.value)} />
        <Button type="submit" variant="contained" endIcon={<SendOutlinedIcon />} disabled={busy || !input.trim()}>
          Send
        </Button>
      </Stack>

      {latestCitations.length > 0 ? (
        <Box component="details">
          <Box component="summary" sx={{ cursor: "pointer", fontSize: "0.875rem", fontWeight: 650 }}>
            Sources ({latestCitations.length})
          </Box>
          <Stack spacing={1.25} sx={{ mt: 1, maxHeight: "38dvh", overflow: "auto" }}>
            {latestCitations.map((citation, index) => (
              <Card key={`${citation.file_id}-${citation.chunk_id}-${index}`}>
                <CardActionArea
                  onClick={() =>
                    navigate(
                      buildFileRoute({
                        fileId: citation.file_id,
                        charStart: citation.char_start,
                        charEnd: citation.char_end,
                        page: citation.page,
                        segmentId: citation.segment_id,
                      }),
                    )
                  }
                >
                  <CardContent>
                    <Stack direction="row" spacing={1.25} alignItems="flex-start">
                      <CitationThumbnail
                        fileId={citation.file_id}
                        filename={sourceLabel(index + 1, citation.filename, citation.source_relpath)}
                      />

                      <Stack spacing={0.75} sx={{ minWidth: 0, flex: 1 }}>
                        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                          <Chip
                            label={`Source ${index + 1}`}
                            size="small"
                            color="primary"
                            variant="outlined"
                          />
                          <Typography variant="subtitle2" fontWeight={600}>
                            {sourceLabel(index + 1, citation.filename, citation.source_relpath)}
                          </Typography>
                        </Stack>

                        {citation.source_relpath ? (
                          <Typography variant="caption" color="text.secondary">
                            {citation.source_relpath}
                          </Typography>
                        ) : null}

                        <Box
                          sx={{
                            p: 1,
                            borderRadius: 1,
                            backgroundColor: "rgba(20,184,166,0.08)",
                            border: "1px solid rgba(20,184,166,0.18)",
                          }}
                        >
                          <Typography
                            variant="body2"
                            sx={{
                              whiteSpace: "pre-wrap",
                              wordBreak: "break-word",
                              lineHeight: 1.55,
                            }}
                          >
                            {citation.snippet ?? "No snippet available."}
                          </Typography>
                        </Box>

                        <Divider />

                        <Button
                          size="small"
                          variant="outlined"
                          startIcon={<OpenInNewOutlinedIcon />}
                          onClick={(event) => {
                            event.stopPropagation();
                            navigate(
                              buildFileRoute({
                                fileId: citation.file_id,
                                charStart: citation.char_start,
                                charEnd: citation.char_end,
                                page: citation.page,
                                segmentId: citation.segment_id,
                              }),
                            );
                          }}
                          sx={{ alignSelf: "flex-start" }}
                        >
                          Open Source
                        </Button>
                      </Stack>
                    </Stack>
                  </CardContent>
                </CardActionArea>
              </Card>
            ))}
          </Stack>
        </Box>
      ) : null}

      {chatMutation.isError ? (
        <Alert severity="error">
          {chatMutation.error instanceof Error
            ? chatMutation.error.message
            : "Chat failed."}
        </Alert>
      ) : null}
    </Stack>
  );
}
