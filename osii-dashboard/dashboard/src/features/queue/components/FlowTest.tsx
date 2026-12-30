import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, Tooltip, Typography } from "@mui/material";
import { useIsMutating, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiJson } from "../../../api/client";
import { flowTestStatus, flowTestError, flowStepLabel, flowTestEntries, type FlowTestReport } from "../../../domain/processingFlowTests";
import type { ProcessingFlow } from "./ProcessingFlowSelect";

const testKey = (id: string) => ["flow-test", id];

// Intake and the editor can both start the same potentially billable test.
export function useFlowTesting(id: string) {
  return useIsMutating({ mutationKey: testKey(id) }) > 0;
}

export function FlowTest({ flow, busy, changed, processorLabel = id => id || "Endpoint" }: {
  flow: ProcessingFlow;
  busy: boolean;
  changed?: boolean;
  processorLabel?: (id?: string) => string;
}) {
  const client = useQueryClient();
  const [reportOpen, setReportOpen] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");
  const test = useMutation({
    mutationKey: testKey(flow.id),
    mutationFn: () => apiJson<FlowTestReport>("/api/processing-flows/" + encodeURIComponent(flow.id) + "/test", { method: "POST" }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["processing-flows"] }),
    onSettled: () => setReportOpen(true),
  });
  const report: FlowTestReport | null | undefined = test.error ? {
    ok: false, tested_at: new Date(test.submittedAt).toISOString(),
    results: [{ step: "test", ok: false, detail: test.error.message }],
  } : flow.test ?? test.data;
  const status = flowTestStatus(report);
  const warning = status.color === "warning";
  const copyReport = async () => {
    try { await navigator.clipboard.writeText(JSON.stringify(report, null, 2)); setCopyStatus("Report copied"); }
    catch { setCopyStatus("Clipboard unavailable. Select the technical details below to copy."); }
  };
  return <>
    <Tooltip title={changed ? "Save changes before testing" : "Run on bundled samples. Model providers may charge for tests."}>
      <span><Button variant="outlined" disabled={busy || changed}
        onClick={() => { setCopyStatus(""); test.mutate(); }}>Test sample</Button></span>
    </Tooltip>
    <Chip size="small" color={status.color} label={busy ? "Working…" : status.label} />
    {report && <Button disabled={busy} onClick={() => { setCopyStatus(""); setReportOpen(true); }}>Results</Button>}
    <Dialog open={reportOpen && Boolean(report)} onClose={() => setReportOpen(false)} fullWidth maxWidth="md">
      <DialogTitle>{flow.name || "Flow"} · Test results</DialogTitle>
      <DialogContent>{report && <Stack spacing={2}>
        <Alert severity={report.ok ? warning ? "warning" : "success" : "error"}>
          <strong>{report.ok ? "The flow can process the sample." : "This flow needs attention."}</strong>
          {warning ? " Each tested file-type rule had a working reader. See the failed reader checks below."
            : !report.ok ? " Failed steps and their errors are shown below." : " All tested steps passed."}
        </Alert>
        {(!report.ok || warning) && <Stack direction="row" flexWrap="wrap">
          <Button component={Link} to="/intake/advanced#services">Check services</Button>
          {report.results.some(step => step.ok !== true && (step.step === "synthesize" || step.step === "embed")) &&
            <Button component={Link} to="/intake/advanced#models">Open model connections</Button>}
        </Stack>}
        <Typography variant="caption">{new Date(report.tested_at).toLocaleString()} · {report.sample || "Sample operation test"}</Typography>
        {flowTestEntries(report).map(({ step, index, attention }) =>
          <Paper variant="outlined" sx={{ p: attention ? 1.5 : 1, overflowWrap: "anywhere" }} key={index}>
            <Stack spacing={1}>
              <Stack direction="row" justifyContent="space-between" gap={1} flexWrap="wrap">
                <Typography fontWeight={700}>{index + 1}. {flowStepLabel(step)}{typeof step.kind === "string" && " · " + step.kind}</Typography>
                <Chip size="small" color={step.ok === true ? "success" : "error"}
                  label={step.ok === true ? "Passed" : step.ok === false ? "Failed" : "Not tested"} />
              </Stack>
              {!attention ? <Typography variant="caption" color="text.secondary">
                {step.attempts ? step.attempts.filter(attempt => attempt.ok).map(attempt => processorLabel(attempt.processor)).join(" → ") : processorLabel(step.processor)}
                {step.detail && step.detail !== "Tiny operation passed" && " · " + step.detail}
              </Typography> : (step.attempts || [step]).map((attempt, i) => <Box key={i}>
                <Typography variant="body2">
                  <strong>{step.attempts && (i + 1) + ". "}{processorLabel(attempt.processor)}</strong>
                  {step.attempts && (attempt.ok === true ? " · passed" : attempt.ok === false ? " · failed" : " · not tested")}
                </Typography>
                {attempt.ok !== true && <Alert severity={step.ok ? "warning" : "error"} sx={{ mt: .5, whiteSpace: "pre-wrap" }}>
                  {flowTestError(attempt)}
                  {(attempt.endpoint || attempt.diagnostics?.endpoint) && <Typography variant="caption" component="div" sx={{ mt: .5 }}>
                    Service: {attempt.endpoint || attempt.diagnostics?.endpoint}
                  </Typography>}
                </Alert>}
                {attempt.ok && attempt.detail && attempt.detail !== "Tiny operation passed" &&
                  <Typography variant="caption" color="text.secondary">{attempt.detail}</Typography>}
              </Box>)}
            </Stack>
          </Paper>)}
        {copyStatus && <Typography role="status">{copyStatus}</Typography>}
        <Box component="details" open={copyStatus.startsWith("Clipboard unavailable") || undefined}>
          <Box component="summary" sx={{ cursor: "pointer" }}>Technical details</Box>
          <Box component="pre" sx={{ maxHeight: 350, overflow: "auto", whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: 12 }}>
            {JSON.stringify(report, null, 2)}
          </Box>
        </Box>
      </Stack>}</DialogContent>
      <DialogActions>
        <Button onClick={() => setReportOpen(false)}>Close</Button>
        <Button variant="contained" onClick={() => void copyReport()}>Copy report</Button>
      </DialogActions>
    </Dialog>
  </>;
}
