import { MoreRows } from "../../components/MoreRows";
import { useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, FormControlLabel, Paper, Stack, Typography } from "@mui/material";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { buildFileRoute, buildRunRoute } from "../../utils/routes";
import { ApiError } from "../../api/client";
import { Coverage } from "./Coverage";
import { Issue, Pending, QueueNotice, RunStatus } from "./RunStatus";
import { active } from "./status";
import { analysisLink, getAnalysis, submitAnalysis, type Findings, type Model, type Offer, type Scope } from "./api";

export function Proposal({ offer, question, scope, model, confirmed, queued }: {
  offer: Offer; question: string; scope: Scope; model: Model; confirmed: boolean; queued: (id: string) => void;
}) {
  const [consent, setConsent] = useState(false);
  const allowed = "sections" in offer ? consent : confirmed;
  const start = useMutation({
    mutationFn: () => submitAnalysis(question, scope, model, allowed, offer),
    retry: false, networkMode: "always", onSuccess: data => queued(data.run_id),
  });
  const methods = { themes: "Themes by decade", roles: "People by role", figures: "Reported figures by decade" };
  return <Stack gap={1.5} alignItems="start">
    {"sections" in offer ? <>
      <Typography fontWeight={700} sx={{ overflowWrap: "anywhere" }}>{question}</Typography>
      <Box sx={{ border: 1, borderColor: "divider", borderRadius: 1.5, p: 1.5, width: "100%" }}>
        <Typography variant="h6" fontWeight={700}>{(offer.documents - offer.missing).toLocaleString()} of {offer.documents.toLocaleString()} {offer.documents === 1 ? "file" : "files"} ready</Typography>
        <Typography variant="body2">{offer.characters.toLocaleString()} characters · {offer.sections.toLocaleString()} {offer.sections === 1 ? "section" : "sections"}</Typography>
        <Typography variant="body2" sx={{ mt: 1 }}><b>{model.model}</b> · {model.host}</Typography>
        <Typography variant="body2">One request per section and up to {offer.combine_calls.toLocaleString()} more to combine findings, plus any retries.</Typography>
        {model.remote && <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          <b>Estimated usage</b> · Roughly {Math.ceil(offer.characters / 4).toLocaleString()} input tokens for English text alone.
          Your provider may also bill for prompts, answers and retries.
        </Typography>}
      </Box>
      {offer.missing > 0 && <Alert severity="warning">{offer.missing} files have no saved text. They will appear as missing in coverage.</Alert>}
      <Typography variant="body2">Follow progress in Queue. You can pause, close this page and resume from the last saved section.</Typography>
      {model.remote && <FormControlLabel sx={{ mx: 0 }} control={<Checkbox size="small" checked={consent}
        onChange={(_, checked) => setConsent(checked)} disabled={start.isPending} />}
        label={<Typography variant="body2">Send this question, filenames, full saved text and findings to <b>{model.host}</b></Typography>} />}
    </> : <>
      <Typography fontWeight={700}>{methods[offer.study.kind]} · {offer.documents.toLocaleString()} {offer.documents === 1 ? "file" : "files"}</Typography>
      {offer.study.subjects.length > 0 && <Stack direction="row" gap={1}>{offer.study.subjects.map(s =>
        <Chip key={s} label={s} size="small" />)}</Stack>}
      <Typography variant="body2">Structured evidence → AI review → Compare fields</Typography>
      <Typography variant="body2">OSII checks all saved text and saves the evidence table and counts.
        Review sends {offer.study.kind === "themes" ? "recurring phrases and " : ""}candidate passages to <b>{model.host}</b> in batches.
        {model.remote && " Provider charges may apply."}</Typography>
    </>}
    <QueueNotice />
    <Button variant="contained" color="secondary" disabled={start.isPending || Boolean(start.data) || (model.remote && !allowed)}
      onClick={() => start.mutate()}>{start.isPending ? "Preparing files…" : "sections" in offer ? "Start analysis in Queue" : "Run analysis"}</Button>
    {start.isPending && <Pending label="Waiting for queue confirmation" />}
    {start.error && <Issue title="Could not confirm submission" error={start.error} context={model.model} submission />}
  </Stack>;
}

type Filter = { value: string; period?: string };
const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

function Plot({ data, select, filter }: { data: Findings; select: (v: Filter) => void; filter?: Filter }) {
  const { groups, periods, study, rows } = data;
  const roles = study.kind === "roles";
  const themes = study.kind === "themes";
  const labels = roles ? groups.map(g => g.value) : themes ? data.vocabulary.map(t => t.label) : study.subjects;
  const cols = Object.keys(periods);
  const max = Math.max(1, ...groups.map(g => g.distinct));
  const heading = roles ? "Documents by candidate name" : themes ? "Share of documents by theme" : "Documents with reported figures · direct matches";
  const dates = (value: string) => {
    const years = [...new Set(rows.filter(r => same(r.value, value) && r.year).map(r => r.year))].sort();
    return years.length > 1 ? years[0] + "–" + years[years.length - 1] : years[0] || "Undated";
  };
  return <Box component="figure" aria-label={heading} sx={{ m: 0, p: 1.5, bgcolor: "background.paper", color: "text.primary", border: 1, borderColor: "divider", borderRadius: 1 }}>
    <Stack direction="row" alignItems="baseline" flexWrap="wrap" gap={1} sx={{ mb: 1 }}>
      <Typography component="figcaption" fontWeight={750}>{heading}</Typography>
      <Typography variant="caption" color="text.secondary">{roles ? "Years with evidence · AI reviewed" : "Distinct documents · AI reviewed"}</Typography>
    </Stack>
    {roles ? <Stack spacing={0.15}>{labels.map((name, i) => {
      const types = [...new Set(rows.filter(r => same(r.value, name)).map(r => r.kind))];
      const review = !types.includes("Credit");
      return <Button key={name} size="small" color="inherit" aria-pressed={filter?.value === name}
        onClick={() => select({ value: name })} sx={{ display: "grid", gridTemplateColumns: "minmax(125px, 32%) 84px 1fr 23px",
          gap: 0.5, px: 0.5, py: 0.25, lineHeight: 1.35, bgcolor: filter?.value === name ? "action.selected" : undefined }}>
        <Box textAlign="left" sx={{ overflowWrap: "anywhere" }}>{name}
          {review && <Typography variant="caption" color="warning.dark" display="block">{types.join(", ")}</Typography>}</Box>
        <Typography variant="caption" color="text.secondary">{dates(name)}</Typography>
        <Box sx={{ bgcolor: "action.hover", height: 13, borderRadius: 0.5 }}>
          <Box sx={{ width: 100 * groups[i].distinct / max + "%", height: "100%", borderRadius: 0.5,
            bgcolor: review ? "#b06624" : "#007483" }} />
        </Box>
        <b>{groups[i].distinct}</b>
      </Button>;
    })}</Stack> :
      <Box sx={{ overflowX: "auto", pb: 0.5 }}>
        <Box sx={{ display: "grid", gap: "4px", alignItems: "stretch", minWidth: 158 + cols.length * 64,
          gridTemplateColumns: "minmax(150px, 2.2fr) repeat(" + cols.length + ", minmax(60px,1fr))" }}>
          <Typography variant="caption" alignSelf="center" color="text.secondary">Decade · files read</Typography>
          {cols.map(p => <Box key={p} textAlign="center"><Typography variant="body2" fontWeight={700}>{p}</Typography>
            <Typography variant="caption" color={periods[p] < 5 ? "warning.dark" : "text.secondary"}>{periods[p]} files</Typography></Box>)}
          {labels.flatMap(label => [
            <Button color="inherit" size="small" key={"label-" + label} sx={{ justifyContent: "start", textAlign: "left", px: 0,
              lineHeight: 1.3, overflowWrap: "anywhere" }} onClick={() => select({ value: label })}>{label}</Button>,
            ...cols.map(period => {
              const g = groups.find(g => same(g.value, label) && g.group === period);
              const n = g?.distinct ?? 0;
              const share = g?.share ?? 0;
              const active = filter?.period === period && filter.value === label;
              return <Button key={label + "-" + period} aria-pressed={active} onClick={() => select({ value: label, period })}
                aria-label={label + ", " + period + ", " + n + " of " + periods[period] + " documents"}
                sx={{ minWidth: 0, px: 0, py: 0.8, display: "block", lineHeight: 1.25, fontVariantNumeric: "tabular-nums",
                  background: "hsl(184, 61%, " + (97 - 81 * Math.sqrt(share / 100)) + "%)",
                  color: share >= 49 ? "white" : "#092930", outline: active ? "2px solid #e99036" : "",
                  "&:hover": { bgcolor: "#164f5c", color: "white" } }}>
                <b>{themes ? share + "%" : n}</b>
                <Box component="span" sx={{ display: "block", fontSize: 11.5, mt: 0.3 }}>
                  {themes ? n + "/" + periods[period] : share + "%"}
                </Box>
              </Button>;
            }),
          ])}
        </Box>
      </Box>}
    {themes && <ThemeChange data={data} filter={filter} />}
    <Typography variant="caption" display="block" color="text.secondary" mt={0.8}>
      {roles ? "Distinct spellings can include OCR variants. Amber entries need review."
        : "Each document counts once per row. Dates use folders and filenames."}
      {themes && " Comparisons use periods with at least five files."}
      {study.kind === "figures" && " Short passages only. Tables and lists may be missed."}
    </Typography>
  </Box>;
}

function ThemeChange({ data, filter }: { data: Findings; filter?: Filter }) {
  const periods = Object.keys(data.periods).filter(p => p !== "Undated" && data.periods[p] >= 5);
  if (periods.length < 2) return null;
  const changes = data.vocabulary.filter(t => !filter || same(t.label, filter.value)).flatMap(({ label }) => {
    const share = (period: string) =>
      data.groups.find(g => g.group === period && same(g.value, label))?.share ?? 0;
    return periods.slice(1).map((p, i) => ({
      label, from: periods[i], to: p, before: share(periods[i]), after: share(p),
    }));
  });
  const largest = changes.sort((a, b) => Math.abs(b.after - b.before) - Math.abs(a.after - a.before))[0];
  if (!largest || largest.before === largest.after) return null;
  return <Typography variant="body2" mt={1}>
    <b>{largest.label}</b> {filter ? "changed most" : "showed the largest shift"} from{" "}
    <b>{largest.before}%</b> in the {largest.from} to <b>{largest.after}%</b> in the {largest.to}.
  </Typography>;
}

function FindingsPanel({ data }: { data: Findings }) {
  const [filter, setFilter] = useState<Filter>();
  const [limit, setLimit] = useState(8);
  const choose = (next?: Filter) => { setFilter(next); setLimit(8); };
  const rows = data.rows.filter(r => !filter || (same(r.value, filter.value) && (!filter.period || filter.period === r.period)));
  const direct = new Set(data.rows.filter(r => r.kind === "Credit").map(r => r.value.toLowerCase()));
  return <Stack spacing={1.25}>
    {data.study.kind === "roles" && <Typography variant="body2">
      <b>{direct.size} names with direct credits</b> · {data.groups.length} distinct spellings across all attributions. Check names against the originals.
    </Typography>}
    {data.study.kind === "figures" && <Stack gap={0.75}>
      <Typography variant="body2" fontWeight={700}>Earliest year found · reporting may predate these examples</Typography>
      {data.study.subjects.map(subject => {
        const first = data.rows.find(r => same(r.value, subject) && r.year);
        return <Typography key={subject} variant="body2"><b>{subject}</b> · {first
          ? <><Link to={buildFileRoute({ fileId: first.file_id, page: first.page, charStart: first.char_start, charEnd: first.char_end })}>
            {first.document.split("/").pop()}</Link> — {first.quote}</> : "No dated match"}</Typography>;
      })}
    </Stack>}
    {data.rows.length > 0 && <Plot data={data} filter={filter} select={choose} />}
    <Box component="details" sx={{ fontSize: "0.83rem", "& summary": { cursor: "pointer", fontWeight: 600 } }}>
      <summary>How this was counted</summary>
      <Typography variant="body2" my={0.75}>Structured evidence found {data.candidates.toLocaleString()} candidates in {data.candidate_documents} documents.
        {" "}{data.model} retained {data.accepted} passages across {data.matched_documents} documents.
        {" "}Compare fields counts distinct file IDs. Missing matches can reflect OCR or search gaps.</Typography>
      {data.study.kind === "figures" && <Typography variant="caption" display="block">
        OSII looks for numbers and units in short English phrases naming a subject. AI checks for reported activity. Lists and tables may be missed.
        The chart counts documents with a match. It does not add up the quantities.
      </Typography>}
      {data.vocabulary.map(t => <Typography key={t.label} variant="caption" display="block"><b>{t.label}</b> · {t.terms.join(", ")}</Typography>)}
      {data.vocabulary.length > 0 && <Typography variant="caption">AI suggested these terms from recurring phrases and checked one passage per candidate theme per document.</Typography>}
    </Box>
    <Stack direction="row" alignItems="center" gap={1}>
      <Typography fontWeight={700} variant="body2">Evidence · {rows.length}</Typography>
      {filter && <Chip size="small" label={[filter.value, filter.period].filter(Boolean).join(" · ")} onDelete={() => choose()} />}
    </Stack>
    {!rows.length && <Typography variant="body2">No matching passages in this selection.</Typography>}
    {rows.slice(0, limit).map((r, i) => <Paper key={i} variant="outlined" sx={{ p: 1.25, overflowWrap: "anywhere" }}>
      <Typography variant="body2" fontWeight={650}>{r.value} · <Link to={buildFileRoute({ fileId: r.file_id,
        page: r.page, charStart: r.char_start, charEnd: r.char_end })}>{r.document.split("/").pop()}</Link>
        {r.page ? " · p. " + r.page : ""}</Typography>
      {r.quote && <Typography variant="body2" fontWeight={650} sx={{ mt: 0.5 }}>{r.quote}</Typography>}
      <Typography variant="body2" sx={{ mt: 0.5 }}>{r.excerpt}</Typography>
    </Paper>)}
    {rows.length > limit && <MoreRows cursor={limit} load={() => setLimit(limit + 20)}>Show more evidence</MoreRows>}
  </Stack>;
}

export function Analysis({ id, scope, model, full = false }: { id: string; scope: Scope; model?: string; full?: boolean }) {
  const [filter, setFilter] = useState({ offset: 0, outcome: "", query: "" });
  const query = useQuery({
    queryKey: ["document-qa", "analysis", id, scope, filter], queryFn: ({ signal }) => getAnalysis(id, scope, signal, filter),
    placeholderData: keepPreviousData,
    retry: false, networkMode: "always",
    refetchInterval: ({ state }) => {
      if (state.error) {
        if (state.error instanceof ApiError && state.error.status < 500) return false;
        return 15_000;
      }
      return state.data && active(state.data.status) ? 4_000 : false;
    },
  });
  const data = query.data;
  return <Stack spacing={1.25} sx={{ minWidth: 0, "& button, & .MuiButton-root": { textTransform: "none" } }}>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
      <Typography sx={{ flex: 1 }} fontWeight={700} variant={full ? "h6" : "subtitle2"}>{data?.question ?? "Analysis"}</Typography>
      {!full && <Button size="small" color="secondary" component={Link} to={analysisLink(id, scope)}>Expand</Button>}
      <Button size="small" color="secondary" component={Link} to={buildRunRoute(id)}>View run</Button>
    </Stack>
    {query.isPending && <Pending label="Checking analysis status" />}
    {query.isError && <Issue title="Could not refresh analysis" error={query.error} context={"Run " + id}
      check={() => void query.refetch()} />}
    {data && !query.isError && <RunStatus data={data} model={model} check={() => void query.refetch()} />}
    {data?.review && <Coverage scope={scope} data={data} review={data.review} filter={filter} change={setFilter}
      refresh={() => void query.refetch()} />}
    {data?.result && <FindingsPanel key={id} data={data.result} />}
  </Stack>;
}
