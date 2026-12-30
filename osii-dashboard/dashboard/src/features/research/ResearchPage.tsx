import { ToolTitle } from "../../components/workbench/ToolWorkspace";
import { WorkHistory, useSaveWork } from "../../components/discovery/WorkHistory";
import { ScopeSuggestions } from "../../components/discovery/ScopeSuggestions";
import { libraryKey } from "../../api/librarySession";
import DownloadOutlined from "@mui/icons-material/DownloadOutlined";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Alert, Box, Button, ButtonGroup, Card, CardContent, MenuItem, CircularProgress, Divider, Stack, TextField, Typography } from "@mui/material";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";

import { ScopePicker } from "../../components/discovery/ScopePicker";
import { MathpixText } from "../../components/text/MathpixText";
import { writeResearchReport } from "../../api/research";
import { applyReportChanges, exportReport, reportChanges, type Change, type ReportDraft, type ReportFormat, type ReportScope, type ReportSource, type ResearchReport } from "../../domain/research";

type SavedDraft = { id?: string; scope: ReportScope; prompt: string; format: ReportFormat; report: ReportDraft | null };
type Proposal = { base: string; response: ResearchReport; changes: Change[] };

function readDraft(key: string): SavedDraft | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "null");
    return saved?.scope && typeof saved.prompt === "string" && ["markdown", "mathpix"].includes(saved.format)
      && (!saved.report || (typeof saved.report.markdown === "string" && Array.isArray(saved.report.sources) && Array.isArray(saved.report.warnings) && saved.report.scope && typeof saved.report.prompt === "string")) ? saved : null;
  } catch { return null; }
}

function downloadReport(report: ReportDraft, extension: "md" | "mmd") {
  const content = exportReport(report, window.location.origin);
  const title = report.markdown.match(/^#\s+(.+)$/m)?.[1] ?? "";
  const name = title.replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-+|-+$/g, "").slice(0, 60);
  const filename = name ? `report-${name}.${extension}` : `research-report.${extension}`;
  const url = URL.createObjectURL(new Blob([content], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url; link.download = filename; link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ReportMarkdown({ text }: { text: string }) {
  return <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]} components={{
    a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
    img: ({ alt }) => <span>{alt}</span>,
  }}>{text}</ReactMarkdown>;
}

export function ResearchPage({ draftKey = "local" }: { draftKey?: string }) {
  const storageKey = libraryKey(`osii:research:v1:${draftKey}`);
  const [params] = useSearchParams();
  const [saved] = useState(() => params.has("file_id") || params.has("collection_id") ? null : readDraft(storageKey));
  const initialScope: ReportScope = params.get("file_id") ? { scope_type: "object", file_id: params.get("file_id")! }
    : params.has("collection_id") ? { scope_type: "collection", collection_id: params.get("collection_id")! }
    : { scope_type: "root" };
  const [scope, setScope] = useState<ReportScope>(params.has("file_id") || params.has("collection_id") ? initialScope : saved?.scope ?? initialScope);
  const [prompt, setPrompt] = useState(saved?.prompt ?? "");
  const [format, setFormat] = useState<ReportFormat>(saved?.format ?? "markdown");
  const [report, setReport] = useState<ReportDraft | null>(saved?.report ?? null);
  const [id, setId] = useState(saved?.id ?? (saved?.report ? crypto.randomUUID() : ""));
  const work = useSaveWork<ReportDraft>("report");
  const last = useRef(saved?.id ? report : null);
  const [previous, setPrevious] = useState<ReportDraft | null>(null);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [improvement, setImprovement] = useState("");
  const [chosenSource, setSelectedSource] = useState<ReportSource | null>(null);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [storageError, setStorageError] = useState(false);
  const editor = useRef<HTMLTextAreaElement>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    try { sessionStorage.setItem(storageKey, JSON.stringify({ id, scope, prompt, format, report })); setStorageError(false); }
    catch { setStorageError(true); }
  }, [id, scope, prompt, format, report, storageKey]);
  useEffect(() => {
    if (!report || !id || last.current === report) return;
    last.current = report;
    const title = report.markdown.match(/^#\s+(.+)$/m)?.[1] || report.prompt;
    work.save(id, title, report, editing);
  }, [id, report]);
  function openReport(item?: ReportDraft, identifier = "") {
    work.flush();
    setId(identifier); setReport(item ?? null); last.current = item ?? null;
    setPrompt(item?.prompt ?? ""); setScope(item?.scope ?? initialScope); setFormat(item?.format ?? "markdown");
    setEditing(false); setProposal(null); setPrevious(null); setSelectedSource(null);
    setImprovement(""); setError(""); setNotice("");
  }
  const ready = Boolean(scope.scope_type === "root" || (scope.scope_type === "collection" ? scope.collection_id : scope.file_id));
  const sources = proposal?.response.sources ?? report?.sources ?? [];
  const citedSources = sources.filter(source => report?.markdown.includes(`](${source.href})`));

  const selectedSource = sources.find(source => source.href === chosenSource?.href) ?? citedSources[0];

  const generate = async (revise: boolean) => {
    if (busy || proposal) return;
    setBusy(true); setError(""); setNotice("");
    const original = report;
    try {
      const response = await writeResearchReport(revise && original ? {
        scope: original.scope, prompt: original.prompt, format: original.format,
        current_markdown: original.markdown, improvement, sources: original.sources,
      } : { scope, prompt, format });
      if (!mounted.current) return;
      if (revise && original) {
        const changes = reportChanges(original.markdown, response.markdown);
        if (!changes.length) setNotice("The writer proposed no changes.");
        else { setPrevious(original); setProposal({ base: original.markdown, response, changes }); setEditing(false); }
      } else {
        setPrevious(null); setId(crypto.randomUUID()); setReport({ ...response, scope, prompt }); setSelectedSource(null); setEditing(false);
      }
    } catch (e) { if (mounted.current) setError((e as Error).message); }
    finally { if (mounted.current) setBusy(false); }
  };

  const decide = (index: number | "all", decision: "accept" | "reject") => {
    if (!proposal || !report) return;
    const changes = proposal.changes.map((change, i) => change.decision === "pending" && (index === "all" || i === index) ? { ...change, decision } : change);
    const markdown = applyReportChanges(proposal.base, changes);
    setReport({ ...report, ...proposal.response, markdown });
    if (changes.every(change => change.decision !== "pending")) {
      setProposal(null); setImprovement(""); setNotice("Review complete. Only accepted changes were applied.");
    } else setProposal({ ...proposal, changes });
  };

  const insert = (prefix: string, suffix = "") => {
    if (!editor.current || !report) return;
    const { selectionStart: start, selectionEnd: end } = editor.current;
    setReport({ ...report, markdown: report.markdown.slice(0, start) + prefix + report.markdown.slice(start, end) + suffix + report.markdown.slice(end) });
    editor.current.focus();
  };
  const inspectLink = (href: string) => {
    const source = sources.find(item => item.href === href);
    if (source) setSelectedSource(source);
    return Boolean(source);
  };

  return <Stack spacing={1.5} sx={{ maxWidth: 1500, mx: "auto" }}>
    <Stack spacing={0.5}>
      <Stack direction="row" justifyContent="space-between" alignItems="center" gap={1} flexWrap="wrap">
        <ToolTitle title="Create a Report" icon="report" help="Choose the source documents and describe the report. Review the proposed steps, check citations and download the finished report. Reopen drafts in History." />
        <ScopePicker value={scope} disabled={busy || Boolean(proposal)} allowedTypes={["root", "collection", "object"]} onChange={value => {
          if (JSON.stringify(value) === JSON.stringify(scope)) return;
          if (report) openReport();
          if (value.scope_type === "root") setScope(value);
          if (value.scope_type === "collection") setScope({ scope_type: "collection", collection_id: value.collection_id });
          if (value.scope_type === "object") setScope({ scope_type: "object", file_id: value.file_id });
        }} />
        <Box sx={{ flex: 1 }} />
        {report && <Button size="small" disabled={busy || Boolean(proposal)} onClick={() => openReport()}>New report</Button>}
        <WorkHistory<ReportDraft> kind="report" restore={openReport} settle={work.settle} disabled={busy || Boolean(proposal)}
          onRemove={removed => { if (removed === id) openReport(); }} />
        {report && <Button variant="contained" startIcon={<DownloadOutlined />}
          onClick={() => downloadReport(report, report.format === "mathpix" ? "mmd" : "md")}>Download report</Button>}
      </Stack>
    </Stack>
    {work.error && <Alert severity="warning">{work.error}</Alert>}
    {!report && <WorkHistory<ReportDraft> cards kind="report" restore={openReport} disabled={busy} />}
    {!report && <Card variant="outlined"><CardContent><Stack spacing={1.25}>
      <Box component="fieldset" disabled={busy || Boolean(proposal)} sx={{ border: 0, p: 0, m: 0, minWidth: 0 }}>
        <Stack spacing={2}>
          <TextField label="What should this report explore?" value={prompt} onChange={event => setPrompt(event.target.value)} multiline minRows={2} maxRows={12}
            placeholder="Describe your question, audience, desired structure, and anything you want compared or investigated…"
            inputProps={{ maxLength: 60000 }} />
        </Stack>
      </Box>
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap alignItems="center">
        <Button variant="contained" disabled={!ready || !prompt.trim() || busy || Boolean(proposal)} onClick={() => void generate(false)}>{busy ? "Writing…" : report ? "Generate a new report" : "Write report"}</Button>
        <ButtonGroup color="secondary" size="small" disabled={busy || Boolean(proposal)} aria-label="Report format">
          <Button variant={format === "markdown" ? "contained" : "outlined"} onClick={() => setFormat("markdown")}>Simple Markdown</Button>
          <Button variant={format === "mathpix" ? "contained" : "outlined"} onClick={() => setFormat("mathpix")}>LaTeX / Mathpix</Button>
        </ButtonGroup>
        <Typography variant="caption" color="text.secondary">Reports use a sample of source passages.</Typography>
      </Stack>
    </Stack></CardContent></Card>}
    {!report && ready && !busy && <ScopeSuggestions scope={scope} tool="report" onSelect={setPrompt} />}
    {storageError && <Alert severity="warning">This browser could not save the draft. Download a copy before leaving.</Alert>}
    {error && <Alert severity="error" onClose={() => setError("")}>{error}</Alert>}
    {notice && <Alert severity="info" onClose={() => setNotice("")}>{notice}</Alert>}
    {busy && <Stack direction="row" spacing={1.5} alignItems="center" role="status"><CircularProgress size={20} /><Typography>Reading the selected evidence and writing your draft…</Typography></Stack>}
    {report && <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "minmax(0, 1fr) 310px" }, gap: 2.5, alignItems: "start" }}>
      <Stack spacing={2} sx={{ minWidth: 0 }}>
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap alignItems="center">
          <ButtonGroup color="secondary" size="small" disabled={busy || Boolean(proposal)}><Button variant={!editing ? "contained" : "outlined"} onClick={() => setEditing(false)}>Read</Button><Button variant={editing ? "contained" : "outlined"} onClick={() => setEditing(true)}>Edit text</Button></ButtonGroup>
          {report.format === "mathpix"
            ? <Button size="small" onClick={() => downloadReport(report, "md")}>Download Markdown</Button>
            : <Button size="small" onClick={() => downloadReport(report, "mmd")}>Download Mathpix</Button>}
          {previous && <Button size="small" disabled={busy || Boolean(proposal)} onClick={() => { const current = report; setReport(previous); setPrevious(current); setSelectedSource(null); }}>Undo / restore</Button>}
        </Stack>
        {report.provider === "extractive" && report.warnings[0] && <Alert severity="info" sx={{ py: 0 }}>{report.warnings[0]}</Alert>}
        <Typography variant="caption" color="text.secondary">{report.model ?? "Source excerpts"} · {report.documents_sampled} / {report.documents_in_scope} documents sampled · {citedSources.length} passage links</Typography>
        <Card variant="outlined"><CardContent sx={{ p: { xs: 2, md: 4 } }}>
          {editing ? <Stack spacing={1}>
            <ButtonGroup color="secondary" size="small"><Button onClick={() => insert("**", "**")}>Bold</Button><Button onClick={() => insert("\n## ")}>Heading</Button><Button onClick={() => insert("\n- ")}>List</Button></ButtonGroup>
            <TextField onBlur={work.flush} inputRef={editor} disabled={busy || Boolean(proposal)} value={report.markdown} onChange={event => setReport({ ...report, markdown: event.target.value })} multiline minRows={24} fullWidth label="Report text"
              helperText="Edit any wording or bibliography details. Keep source links beside the claims they support. Choose Read to see the formatted report." inputProps={{ maxLength: 120000 }} />
          </Stack> : <Box sx={{ overflowWrap: "anywhere", lineHeight: 1.7, "& h1": { mt: 0, fontSize: "1.72rem", lineHeight: 1.25 }, "& h2": { mt: 4, lineHeight: 1.35 }, "& a": { color: "text.primary", fontWeight: 600, fontSize: "0.88em", textDecorationColor: "primary.dark", textUnderlineOffset: 3 }, "& th": { bgcolor: "action.hover" }, "& blockquote": { borderLeft: "3px solid", borderColor: "primary.light", pl: 2, ml: 0 }, "& table": { display: "block", overflow: "auto", borderCollapse: "collapse" }, "& td, & th": { border: "1px solid", borderColor: "divider", p: 1 }, "& pre": { overflow: "auto" } }}
            onClick={event => {
              const link = (event.target as Element).closest("a");
              if (link && inspectLink(link.getAttribute("href") ?? "")) event.preventDefault();
            }}>
            {report.format === "mathpix" ? <MathpixText text={report.markdown} controls={false} /> : <ReportMarkdown text={report.markdown} />}
          </Box>}
        </CardContent></Card>
        {report.warnings.slice(report.provider === "extractive" ? 1 : 0).map((warning, i) => <Typography key={i} variant="caption" color="text.secondary">{warning}</Typography>)}
      </Stack>
      <Stack spacing={2} sx={{ position: { lg: "sticky" }, top: 86, minWidth: 0, maxHeight: { lg: "calc(100dvh - 115px)" }, overflowY: "auto", "& > *": { flexShrink: 0 } }}>
        <Card variant="outlined"><CardContent><Stack spacing={1.5}>
          <Typography variant="h6">Source passages</Typography>
          {selectedSource ? <>
            <TextField select size="small" fullWidth label="Source" value={selectedSource.href}
              onChange={event => setSelectedSource(sources.find(source => source.href === event.target.value) ?? null)}>
              {sources.filter(source => source === selectedSource || citedSources.includes(source)).map(source =>
                <MenuItem key={source.id} value={source.href}>{source.filename}{source.page ? " · p. " + source.page : ""}</MenuItem>)}
            </TextField>
            <Box component="blockquote" sx={{ m: 0, p: 1.5, borderLeft: "3px solid", borderColor: "primary.dark", bgcolor: "action.hover", maxHeight: "23dvh", overflow: "auto", fontSize: "0.9rem" }}>{selectedSource.excerpt}</Box>
            <Button component="a" size="small" href={selectedSource.href} target="_blank" rel="noopener" variant="outlined" color="secondary">Open original{selectedSource.page ? " · p. " + selectedSource.page : ""} ↗</Button>
            <Box component="details" sx={{ fontSize: "0.75rem", overflowWrap: "anywhere" }}><summary>Source details</summary><p>{selectedSource.id} · Characters {selectedSource.char_start}–{selectedSource.char_end}</p><p>{selectedSource.source_relpath}</p><p>Representation: {selectedSource.representation_id}</p><p>Extracted text SHA-256: {selectedSource.text_sha256}</p></Box>
          </> : <Typography color="text.secondary" variant="body2">No source links in this draft.</Typography>}
        </Stack></CardContent></Card>
        <Card variant="outlined"><CardContent><Stack spacing={1.5}>
          <Typography variant="h6">Make it better</Typography>
          <TextField label="Request improvements" multiline minRows={3} maxRows={10} value={improvement} disabled={busy || Boolean(proposal)} onChange={event => setImprovement(event.target.value)} placeholder="Expand the comparison, clarify the conclusion, or adjust the tone…" inputProps={{ maxLength: 30000 }} />
          <Typography variant="caption" color="text.secondary">Uses this report’s original selection. Changes appear below for your review.</Typography>
          <Button variant="contained" disabled={busy || Boolean(proposal) || !improvement.trim()} onClick={() => void generate(true)}>Propose changes</Button>
        </Stack></CardContent></Card>
        {proposal && <Card variant="outlined" onClick={event => {
          const link = (event.target as Element).closest("a");
          if (link && inspectLink(link.getAttribute("href") ?? "")) event.preventDefault();
        }}><CardContent><Stack spacing={1.5}>
          <Typography variant="h6">Review changes</Typography>
          <Typography variant="body2">{proposal.changes.filter(change => change.decision === "pending").length} changes waiting for review</Typography>
          <Stack direction="row" spacing={1}><Button variant="contained" size="small" onClick={() => decide("all", "accept")}>Accept all</Button><Button size="small" onClick={() => decide("all", "reject")}>Reject remaining</Button></Stack>
          <Divider />
          {proposal.changes.map((change, index) => <Stack key={index} spacing={1}>
            <Typography variant="subtitle2">Change {index + 1}{change.decision !== "pending" ? ` · ${change.decision === "accept" ? "Accepted" : "Rejected"}` : ""}</Typography>
            {change.before && <Box sx={{ p: 1, bgcolor: "rgba(200,40,40,.08)", borderLeft: "3px solid #b83232", whiteSpace: "pre-wrap", fontSize: "0.8rem", overflowWrap: "anywhere", maxHeight: 220, overflow: "auto" }}><Typography variant="caption" fontWeight={700}>Removed</Typography><Box component="del" sx={{ display: "block" }}><ReportMarkdown text={change.before} /></Box></Box>}
            {change.after && <Box sx={{ p: 1, bgcolor: "rgba(20,150,90,.08)", borderLeft: "3px solid #21854b", whiteSpace: "pre-wrap", fontSize: "0.8rem", overflowWrap: "anywhere", maxHeight: 220, overflow: "auto" }}><Typography variant="caption" fontWeight={700}>Added</Typography><Box component="ins" sx={{ display: "block", textDecoration: "none" }}><ReportMarkdown text={change.after} /></Box></Box>}
            {change.decision === "pending" && <Stack direction="row" spacing={1}><Button size="small" onClick={() => decide(index, "accept")}>Accept</Button><Button size="small" color="secondary" onClick={() => decide(index, "reject")}>Reject</Button></Stack>}
          </Stack>)}
        </Stack></CardContent></Card>}
      </Stack>
    </Box>}
  </Stack>;
}
