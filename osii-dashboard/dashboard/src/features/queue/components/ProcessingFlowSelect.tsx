import { Chip, MenuItem, Stack, TextField, Tooltip, Typography } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { apiJson } from "../../../api/client";
import type { ProcessorOperation } from "../../../api/tools";
import { actionLabels, processorAction } from "../../../domain/processorActions";
import type { FlowTestReport } from "../../../domain/processingFlowTests";

export type ProcessingFlow = {
  id: string;
  name: string;
  description?: string;
  routes: { name: string; extensions: string[]; extractor: string; fallbacks?: string[] }[];
  run_synthesis: boolean;
  run_enrichment: boolean;
  build_embeddings: boolean;
  synthesizer_name: string;
  enricher_name: string;
  enricher_operation?: ProcessorOperation;
  enricher_action?: string;
  chunk_size: number;
  chunk_overlap: number;
  fingerprint: string;
  test?: FlowTestReport | null;
};

export function useProcessingFlows(enabled = true) {
  return useQuery({
    queryKey: ["processing-flows"], enabled,
    queryFn: () => apiJson<{ flows: ProcessingFlow[]; default_flow_id?: string }>("/api/processing-flows"),
  });
}

export function flowEnricherLabel(flow: ProcessingFlow) {
  return flow.enricher_operation
    ? actionLabels[processorAction(flow.enricher_operation, flow.enricher_action)] : "Run enricher";
}

export function FlowSteps({ flow }: { flow: ProcessingFlow }) {
  return <Stack direction="row" gap={.75} flexWrap="wrap" alignItems="center" aria-label="Enabled processors">
    <Tooltip title="Extractor"><Chip color="secondary" variant="outlined" size="small" label="Read text" /></Tooltip>
    {(flow.run_synthesis || flow.run_enrichment || flow.build_embeddings) && <Typography color="text.secondary" aria-hidden>→</Typography>}
    {flow.run_synthesis && <Tooltip title={"Synthesizer · " + flow.synthesizer_name}><Chip size="small" label="Summarize" /></Tooltip>}
    {flow.run_enrichment && <Tooltip title={"Enricher · " + flow.enricher_name}><Chip size="small" label={flowEnricherLabel(flow)} /></Tooltip>}
    {flow.build_embeddings && <Tooltip title="Embedder"><Chip size="small" label="Build search index" /></Tooltip>}
  </Stack>;
}

export function ProcessingFlowSelect({ value, onChange, automatic = false }: { value: string; automatic?: boolean; onChange: (id: string) => void }) {
  const flows = useProcessingFlows();
  const flow = flows.data?.flows.find(item => item.id === value);
  return <Stack spacing={1}>
    <TextField select size="small" fullWidth label="Processing flow" value={value} onChange={event => onChange(event.target.value)}>
      {automatic && <MenuItem value=":automatic">Automatic</MenuItem>}
      {automatic && value !== ":automatic" && !flow && <MenuItem value={value} disabled>
        {flows.isPending ? "Loading flow…" : "Unavailable flow"}
      </MenuItem>}
      {(flows.data?.flows ?? (automatic ? [] : [{ id: "bundled", name: "Basic" }])).map(item => <MenuItem key={item.id} value={item.id}>{item.name}</MenuItem>)}
    </TextField>
    {flow?.description && <Typography variant="caption" color="text.secondary">{flow.description}</Typography>}
    {flow && <FlowSteps flow={flow} />}
    {!automatic && flow?.test?.ok === false && <Typography variant="caption" color="warning.main">Sample test failed</Typography>}
  </Stack>;
}
