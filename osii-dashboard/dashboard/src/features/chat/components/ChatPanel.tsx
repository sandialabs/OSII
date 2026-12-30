import { WorkHistory, useSaveWork } from "../../../components/discovery/WorkHistory";
import { useEffect, useId, useRef, useState } from "react";
import { sourceLabel } from "../../../domain/citations";
import { useMutation, useQuery } from "@tanstack/react-query";
import { compareRag, getRagProfiles } from "../../../api/chat";
import { InspectAgentTrace, RagProfileControls, RagRunDetails, RagComparisonPanel } from "./RagExperiments";
import type { RagComparison, RagTrace } from "../types";
import type { AgentTrace, TraceEvidence } from "../traceTypes";
import { ApiError } from "../../../api/client";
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
import { ToolTitle } from "../../../components/workbench/ToolWorkspace";
import { ScopePicker } from "../../../components/discovery/ScopePicker";
import { getObjectSourceUrl } from "../../../api/source";
import type {
  ChatCitation,
  ChatMessage,
  ScopeDescribeRequest,
} from "../../../api/types";
import { buildFileRoute } from "../../../utils/routes";
import { libraryId } from "../../../api/librarySession";
import { ScopeSuggestions } from "../../../components/discovery/ScopeSuggestions";
import { removeThreadPrompts } from "../../../utils/activityHistory";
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
  agentTrace?: AgentTrace | null;
};

function scopeLabel(scope: ScopeDescribeRequest): string {
  if (scope.scope_type === "root") return "Root";
  if (scope.scope_type === "folder") return "Folder";
  if (scope.scope_type === "collection") return "Collection";
  return "File";
}

function prepareAnswerMarkdown(text: string, count: number): string {
  return text.replace(/【(\d+)†L\d+(?:-L?\d+)?】/g, "[$1]")
    .replace(/\[(\d+)\](?!\()/g, (original, number) =>
      Number(number) > 0 && Number(number) <= count ? '[' + number + '](#citation-' + number + ')' : original);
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

type SavedChat = { failed?: boolean; scope: ScopeDescribeRequest; messages: DisplayChatMessage[]; profileId: string };

export function ChatPanel({ scope: initialScope }: ChatPanelProps) {
  const [scope, setScope] = useState(initialScope);
  const thread = useRef("");
  const restored = useRef(false);
  const work = useSaveWork<SavedChat>("chat");
  const navigate = useNavigate();
  const chatMutation = useChat();
  const recentPrompts = useActivityHistory("chat_prompt");

  function openTraceSource(item: TraceEvidence) {
    if (!item.file_id) return;
    const origin = item.source_origin;
    const page = item.page ?? origin?.page ?? (Array.isArray(origin?.pages) ? origin.pages[0] : undefined);
    const segment = item.segment_id ?? (Array.isArray(origin?.segment_ids) ? origin.segment_ids[0] : undefined);
    navigate(buildFileRoute({ fileId: item.file_id, charStart: item.char_start, charEnd: item.char_end,
      page: typeof page === "number" ? page : undefined, segmentId: typeof segment === "string" ? segment : undefined }));
  }

  const [profileId, setProfileId] = useState("default");
  const [comparisonIds, setComparisonIds] = useState(["lexical-v1", "hybrid-v1"]);
  const [comparison, setComparison] = useState<RagComparison | null>(null);
  const [comparisonError, setComparisonError] = useState("");
  const [panel, setPanel] = useState<"tips" | "options" | null>("tips");
  const panelId = useId();
  const profilesQuery = useQuery({
    queryKey: ["rag-profiles"], queryFn: getRagProfiles, enabled: panel === "options",
  });
  const comparisonMutation = useMutation({ mutationFn: compareRag });
  const epoch = useRef(0);
  const scopeKey = JSON.stringify(initialScope);
  const busy = chatMutation.isPending || comparisonMutation.isPending;

  useEffect(() => {
    epoch.current += 1;
    setHistory([]); setComparison(null); setComparisonError("");
    chatMutation.reset(); comparisonMutation.reset();
    return () => { epoch.current += 1; };
  }, [scopeKey]);

  const [input, setInput] = useState("");
  const [history, setHistory] = useState<DisplayChatMessage[]>([]);
  function start(chat?: SavedChat, id = "") {
    epoch.current += 1;
    thread.current = id; restored.current = Boolean(chat);
    setInput(""); setScope(chat?.scope ?? scope);
    setHistory(chat?.messages ?? []); setComparison(null); setComparisonError("");
    if (chat) setProfileId(chat.profileId);
    setPanel(chat ? null : "tips"); chatMutation.reset();
  }
  const removed = (id: string) => {
    removeThreadPrompts(id);
    if (thread.current === id) start();
  };
  const questionField = useRef<HTMLTextAreaElement>(null);
  const conversation = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const pane = conversation.current;
    if (pane) pane.scrollTop = restored.current && history.length <= 2 ? 0 : pane.scrollHeight;
  }, [history, chatMutation.isPending]);

  const selectPrompt = (prompt: string) => {
    setInput(prompt);
    setPanel(null);
    questionField.current?.focus();
  };

  const reuse = {
    questions: (chat: SavedChat) => chat.messages.filter(message => message.role === "user").map(message => message.content),
    select: selectPrompt, shortcuts: recentPrompts,
  };

  const handleSend = async () => {
    const query = input.trim();
    if (!query) return;
    restored.current = false;
    const id = thread.current || (thread.current = crypto.randomUUID());

    if (!libraryId()) recentPrompts.add({ text: query, scope });
    const requestHistory = boundedHistory();
    const requestEpoch = epoch.current;

    const nextHistory: DisplayChatMessage[] = [
      ...history,
      { role: "user", content: query },
    ];

    setHistory(nextHistory);
    setInput("");
    if (panel === "tips") setPanel(null);

    try {
      const response = await chatMutation.mutateAsync({
        query,
        scope,
        history: requestHistory,
        profile_id: profileId,
        include_trace: true,
      });
      const messages: DisplayChatMessage[] = [
        ...nextHistory,
        {
          role: "assistant",
          content: response.answer,
          citations: response.citations,
          provider: response.provider,
          fallbackUsed: response.fallback_used,
          model: response.model,
          experiment: response.experiment,
          agentTrace: response.agent_trace,
        },
      ];
      work.save(id, messages[0].content, { scope, profileId, messages });
      if (requestEpoch === epoch.current) setHistory(messages);
    } catch (error) {
      if (requestEpoch !== epoch.current) return;
      work.save(id, nextHistory[0].content, { scope, profileId, failed: true, messages: [
        ...nextHistory, { role: "assistant", content: "Chat request failed." },
      ] });
      setHistory([
        ...nextHistory,
        {
          role: "assistant",
          agentTrace: error instanceof ApiError ? (error.data as { agent_trace?: AgentTrace } | null)?.agent_trace : undefined,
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
        history: boundedHistory(), profile_ids: comparisonIds, include_trace: true });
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

  return (
    <Stack spacing={1.5}>
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
        <ToolTitle title="Chat" icon="chat" help="Ask follow-up questions using passages from the selected documents. In History, open a chat to resume it or choose Reuse to edit a previous question here." />
        <Box sx={{ maxWidth: "100%", minWidth: 0 }}>
          <ScopePicker label="Ask about" value={scope} disabled={busy} onChange={next => {
            if (JSON.stringify(scope) === JSON.stringify(next)) return;
            start();
            setScope(next);
          }} />
        </Box>
        <Stack direction="row" gap={0.25} flexWrap="wrap" sx={{ ml: { sm: "auto" }, "& .MuiButton-root": { color: "text.primary", textTransform: "none" } }}>
          {history.length > 0 && <Button size="small" disabled={busy} onClick={() => start()}>New chat</Button>}
          <WorkHistory<SavedChat> kind="chat" restore={start} reuse={reuse} disabled={busy} settle={work.settle} onRemove={removed} />
          {([
            ["tips", "Quick tips"],
            ["options", "Chat options"],
          ] as const).map(([id, label]) => (
            <Button key={id} size="small" color={panel === id ? "primary" : "inherit"}
              aria-expanded={panel === id} aria-controls={panel === id ? panelId : undefined}
              onClick={() => setPanel(current => current === id ? null : id)}>
              {label}
            </Button>
          ))}
        </Stack>
      </Stack>

      {work.error && <Alert severity="warning">{work.error}</Alert>}
      {!history.length && !comparison && panel === "tips" &&
        <WorkHistory<SavedChat> cards kind="chat" restore={start} reuse={reuse} disabled={busy} onRemove={removed} />}
      {panel && <Stack id={panelId} spacing={1} sx={{ maxHeight: "min(40dvh, 320px)", overflow: "auto" }}>
        {panel === "tips" && <ScopeSuggestions scope={scope} tool="chat" onSelect={selectPrompt} />}
        {panel === "options" && <>
          {profilesQuery.isLoading && <CircularProgress size={18} aria-label="Loading chat options" />}
          {profilesQuery.data && <RagProfileControls catalog={profilesQuery.data} selected={profileId}
            onSelect={value => { epoch.current += 1; thread.current = ""; setProfileId(value); setHistory([]); setComparison(null); setComparisonError(""); chatMutation.reset(); }}
            comparison={comparisonIds} onComparison={setComparisonIds} busy={busy}
            onCompare={() => void handleCompare()} canCompare={Boolean(input.trim())} />}
          {profilesQuery.error && <Alert severity="info">RAG experiment controls are unavailable: {profilesQuery.error.message}</Alert>}
          {comparisonMutation.isPending && <Typography>Comparing selected modes…</Typography>}
          {comparisonError && <Alert severity="error">{comparisonError}</Alert>}
        </>}
      </Stack>}
      {comparison && profilesQuery.data && <RagComparisonPanel value={comparison} catalog={profilesQuery.data}
        onDownload={downloadComparison} onOpenEvidence={openTraceSource} />}

      <Box ref={conversation} role="log" aria-label="Conversation" tabIndex={0}
        sx={{ minHeight: history.length ? 120 : 0, maxHeight: "min(52dvh, 700px)", overflowY: "auto", overflowWrap: "anywhere" }}>
        {history.length === 0 ? null : (
          <Stack spacing={1.5}>
            {history.map((message, index) => (
              <Card key={`${message.role}-${index}`} variant="outlined">
                <CardContent sx={{ py: 1.25 }}>
                  <Stack spacing={0.75}>
                    <Typography variant="caption" color="text.secondary">
                      {message.role === "user" ? "You" : `Assistant · ${message.provider ?? "unknown provider"}${message.fallbackUsed ? " (fallback)" : ""}`}
                    </Typography>

                    {message.agentTrace ? <InspectAgentTrace trace={message.agentTrace} onOpenEvidence={openTraceSource} /> :
                      message.experiment && <RagRunDetails trace={message.experiment} />}
                    {message.role === "assistant" ? (
                      <Box
                        sx={{
                          "& p": { mt: 0, mb: 1.1 },
                          "& table": { display: "block", overflowX: "auto", borderCollapse: "collapse", my: 1.5 },
                          "& td, & th": { p: 1, borderBottom: 1, borderColor: "divider", textAlign: "left" },
                          "& th": { bgcolor: "action.hover" },
                          "& td[align=right], & th[align=right]": { textAlign: "right", fontVariantNumeric: "tabular-nums" },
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
                            color: "text.primary",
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

                              if (href.startsWith("#citation-")) {
                                const marker = href.replace("#citation-", "");
                                const citation = getCitationForMarker(marker, message.citations);

                                return (
                                  <Box
                                    component="a"
                                    href={citation ? buildFileRoute({
                                      fileId: citation.file_id, charStart: citation.char_start,
                                      charEnd: citation.char_end, page: citation.page, segmentId: citation.segment_id,
                                    }) : undefined}
                                    target="_blank" rel="noopener noreferrer"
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
                          {prepareAnswerMarkdown(message.content, message.citations?.length ?? 0)}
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
          inputRef={questionField} inputProps={{ maxLength: 4000 }} label="Question" value={input}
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
                <CardActionArea component="a" target="_blank" rel="noopener noreferrer"
                  href={buildFileRoute({
                    fileId: citation.file_id, charStart: citation.char_start, charEnd: citation.char_end,
                    page: citation.page, segmentId: citation.segment_id,
                  })}>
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

                        <Stack direction="row" alignItems="center" gap={0.5}>
                          <OpenInNewOutlinedIcon fontSize="small" />
                          <Typography variant="body2" fontWeight={650}>Open source</Typography>
                        </Stack>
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
