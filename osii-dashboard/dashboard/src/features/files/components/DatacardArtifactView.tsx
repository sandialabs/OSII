import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Box,
  Button,
  Chip,
  Collapse,
  Divider,
  LinearProgress,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import ContentCopyOutlinedIcon from "@mui/icons-material/ContentCopyOutlined";
import DownloadOutlinedIcon from "@mui/icons-material/DownloadOutlined";
import PictureAsPdfOutlinedIcon from "@mui/icons-material/PictureAsPdfOutlined";
import UnfoldLessOutlinedIcon from "@mui/icons-material/UnfoldLessOutlined";
import UnfoldMoreOutlinedIcon from "@mui/icons-material/UnfoldMoreOutlined";
import ExpandMoreOutlinedIcon from "@mui/icons-material/ExpandMoreOutlined";
import { useEffect, useMemo, useState } from "react";

import type { StandardDatacardArtifact } from "../../../api/types";
import { jsonNodeOpenForCommand, type JsonExpansionCommand } from "../datacardExpansion";
import {
  countPopulatedPaths,
  fieldLabel,
  missingDatacardFields,
  safeDownloadName,
} from "../datacardPresentation";

function downloadBlob(content: BlobPart, type: string, filename: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function JsonValue({ name, value, depth = 0, expansionCommand }: {
  name?: string;
  value: unknown;
  depth?: number;
  expansionCommand: JsonExpansionCommand;
}) {
  const complex = value !== null && typeof value === "object";
  if (!complex) {
    const color = typeof value === "string" ? "success.main"
      : typeof value === "number" ? "info.main"
        : typeof value === "boolean" ? "warning.main" : "text.secondary";
    return (
      <Stack direction="row" spacing={1} sx={{ py: 0.35, pl: depth * 1.5, minWidth: 0 }}>
        {name ? <Typography component="span" variant="body2" fontWeight={600}>{name}:</Typography> : null}
        <Typography component="span" variant="body2" color={color} sx={{ overflowWrap: "anywhere" }}>
          {typeof value === "string" ? `“${value}”` : String(value)}
        </Typography>
      </Stack>
    );
  }

  const entries = Array.isArray(value)
    ? value.map((child, index) => [String(index), child] as const)
    : Object.entries(value as Record<string, unknown>);
  // Every JSON node starts open. Explicit Expand all / Collapse all commands
  // reset every node, after which each field remains independently toggleable.
  const [open, setOpen] = useState(true);
  useEffect(() => {
    setOpen(jsonNodeOpenForCommand(expansionCommand));
  }, [expansionCommand]);
  const visible = open;
  return (
    <Box sx={{ pl: depth * 1.5 }}>
      <Button
        size="small"
        color="inherit"
        onClick={() => setOpen(current => !current)}
        startIcon={visible ? <UnfoldLessOutlinedIcon /> : <UnfoldMoreOutlinedIcon />}
        sx={{ textTransform: "none", justifyContent: "flex-start", minWidth: 0, px: 0.5 }}
      >
        <Typography component="span" variant="body2" fontWeight={600}>
          {name ?? "Data card"}
        </Typography>
      </Button>
      <Collapse in={visible} timeout="auto" unmountOnExit>
        <Box sx={{ borderLeft: "1px solid", borderColor: "divider", ml: 0.75 }}>
          {entries.map(([key, child]) => (
            <JsonValue
              key={key}
              name={Array.isArray(value) ? `[${key}]` : fieldLabel(key)}
              value={child}
              depth={depth + 1}
              expansionCommand={expansionCommand}
            />
          ))}
        </Box>
      </Collapse>
    </Box>
  );
}

async function exportPdf(artifact: StandardDatacardArtifact, missing: ReturnType<typeof missingDatacardFields>) {
  const { jsPDF } = await import("jspdf");
  const pdf = new jsPDF({ unit: "pt", format: "letter" });
  const margin = 46;
  const width = pdf.internal.pageSize.getWidth() - margin * 2;
  const height = pdf.internal.pageSize.getHeight();
  let y = margin;
  const write = (text: string, size = 9, spacing = 13) => {
    pdf.setFontSize(size);
    const lines = pdf.splitTextToSize(text, width) as string[];
    for (const line of lines) {
      if (y > height - margin) { pdf.addPage(); y = margin; }
      pdf.text(line, margin, y);
      y += spacing;
    }
  };

  write(artifact.title, 16, 20);
  write(`${artifact.schema_family}${artifact.schema_version ? ` · ${artifact.schema_version}` : ""}`, 10, 16);
  write(`Unfilled reference-profile fields: ${missing.length}`, 10, 18);
  if (missing.length) {
    write("UNFILLED FIELDS", 11, 16);
    missing.forEach(field => write(`• ${field.path} (${field.review === "human" ? "human review" : "metadata"})`));
  }
  y += 8;
  write("JSON", 11, 16);
  pdf.setFont("courier", "normal");
  write(JSON.stringify(artifact.card, null, 2), 7.5, 10);
  pdf.save(safeDownloadName(artifact.title, "pdf"));
}

export function DatacardArtifactView({ artifact }: { artifact: StandardDatacardArtifact }) {
  const [query, setQuery] = useState("");
  const [expansionCommand, setExpansionCommand] = useState<JsonExpansionCommand>({
    version: 0,
    expanded: true,
  });
  const [status, setStatus] = useState("");
  const card = artifact.card ?? {};
  const missing = useMemo(() => missingDatacardFields(card), [card]);
  const populated = useMemo(() => countPopulatedPaths(card), [card]);
  const total = populated + missing.length;
  const filtered = missing.filter(field => `${field.path} ${field.label}`.toLowerCase().includes(query.toLowerCase()));
  const grouped = filtered.reduce<Record<string, typeof filtered>>((groups, field) => {
    (groups[field.category] ??= []).push(field);
    return groups;
  }, {});
  const json = JSON.stringify(card, null, 2);
  const filename = typeof card.discoverability === "object" && card.discoverability
    ? (((card.discoverability as Record<string, unknown>).datacard as Record<string, unknown> | undefined)?.filename as string | undefined)
    : undefined;

  const copyJson = async () => {
    try {
      await navigator.clipboard.writeText(json);
      setStatus("JSON copied.");
    } catch {
      setStatus("Clipboard access is unavailable.");
    }
  };

  return (
    <Stack spacing={2}>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack spacing={1.5}>
          <Stack direction={{ xs: "column", md: "row" }} justifyContent="space-between" gap={1}>
            <Box>
              <Typography variant="h6">Completion overview</Typography>
              <Typography variant="body2" color="text.secondary">
                Compared with the Genesis minimal profiles for capabilities enabled by this card.
              </Typography>
            </Box>
            <Stack direction="row" spacing={1} flexWrap="wrap">
              <Chip color="success" label={`${populated} populated`} />
              <Chip color={missing.length ? "warning" : "success"} label={`${missing.length} unfilled`} />
              <Chip variant="outlined" label={`${missing.filter(item => item.review === "human").length} need human review`} />
            </Stack>
          </Stack>
          <LinearProgress variant="determinate" value={total ? populated / total * 100 : 100} sx={{ height: 8, borderRadius: 4 }} />
        </Stack>
      </Paper>

      <Accordion variant="outlined" disableGutters>
        <AccordionSummary expandIcon={<ExpandMoreOutlinedIcon />}>
          <Stack direction="row" spacing={1} alignItems="center">
            <Typography variant="h6">Unfilled fields</Typography>
            <Chip size="small" color={missing.length ? "warning" : "success"} label={missing.length} />
          </Stack>
        </AccordionSummary>
        <AccordionDetails>
          <Stack spacing={1.5}>
            <TextField
              size="small"
              label="Filter fields"
              value={query}
              onChange={event => setQuery(event.target.value)}
            />
            {filtered.length === 0 ? (
              <Typography color="text.secondary">No matching unfilled fields.</Typography>
            ) : Object.entries(grouped).map(([category, fields]) => (
              <Accordion key={category} variant="outlined" disableGutters>
                <AccordionSummary expandIcon={<ExpandMoreOutlinedIcon />}>
                  <Stack direction="row" spacing={1} alignItems="center">
                    <Typography variant="subtitle2">{fields[0]?.categoryLabel ?? category}</Typography>
                    <Chip size="small" variant="outlined" label={fields.length} />
                  </Stack>
                </AccordionSummary>
                <AccordionDetails>
                  <Stack direction="row" gap={0.75} flexWrap="wrap">
                    {fields.map(field => (
                      <Chip
                        key={field.path}
                        label={field.path}
                        color={field.review === "human" ? "warning" : "default"}
                        variant={field.review === "human" ? "filled" : "outlined"}
                        title={`${field.label} · ${field.review === "human" ? "Human confirmation required" : "Metadata not populated"}`}
                      />
                    ))}
                  </Stack>
                </AccordionDetails>
              </Accordion>
            ))}
          </Stack>
        </AccordionDetails>
      </Accordion>

      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack spacing={1.5}>
          <Stack direction={{ xs: "column", md: "row" }} justifyContent="space-between" gap={1}>
            <Box>
              <Typography variant="h6">Data-card JSON</Typography>
              <Typography variant="body2" color="text.secondary">Structured, collapsible view of the canonical JSON value.</Typography>
            </Box>
            <Stack direction="row" gap={0.5} flexWrap="wrap">
              <Button
                size="small"
                startIcon={<UnfoldMoreOutlinedIcon />}
                onClick={() => setExpansionCommand(current => ({
                  version: current.version + 1,
                  expanded: true,
                }))}
              >
                Expand all
              </Button>
              <Button
                size="small"
                startIcon={<UnfoldLessOutlinedIcon />}
                onClick={() => setExpansionCommand(current => ({
                  version: current.version + 1,
                  expanded: false,
                }))}
              >
                Collapse all
              </Button>
              <Button size="small" startIcon={<ContentCopyOutlinedIcon />} onClick={() => void copyJson()}>Copy JSON</Button>
              <Button size="small" startIcon={<DownloadOutlinedIcon />} onClick={() => downloadBlob(json, "application/json", safeDownloadName(filename ?? artifact.title, "json"))}>Download JSON</Button>
              <Button size="small" variant="contained" startIcon={<PictureAsPdfOutlinedIcon />} onClick={() => void exportPdf(artifact, missing)}>Download PDF</Button>
            </Stack>
          </Stack>
          {status ? <Typography variant="caption" aria-live="polite">{status}</Typography> : null}
          <Divider />
          <Box sx={{ fontFamily: "monospace", bgcolor: "action.hover", borderRadius: 1, p: 1.5 }}>
            <JsonValue value={card} expansionCommand={expansionCommand} />
          </Box>
        </Stack>
      </Paper>
    </Stack>
  );
}
