import { useEffect, useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  Accordion, AccordionDetails, AccordionSummary, Alert, Box, Button, Dialog, DialogActions,
  DialogContent, DialogTitle, Divider, Stack, TextField, Typography, type AlertColor,
} from "@mui/material";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { controlCapabilityService, createProcessorEndpoint, getCapabilityServiceLogs } from "../../../api/queue";
import type { ManagedCapabilityService, SetupSummary } from "../../../api/types";
import { processorDetailsPath } from "../processorDetails";
import { ServiceRow } from "./ServiceRow";
import { serviceTestsKey } from "../serviceTests";

export function useRefreshServices() {
  const client = useQueryClient();
  return () => {
    void client.resetQueries({ queryKey: serviceTestsKey });
    return Promise.all([
      ["admin"], ["service-endpoints"], ["service-summary"], ["tool-catalog"], ["processing-flows"], ["intake", "readiness"], ["quick-intake"],
    ].map(queryKey => client.invalidateQueries({ queryKey })));
  };
}

export function RegisterProcessor({ intake = false }: { intake?: boolean }) {
  const navigate = useNavigate();
  const refresh = useRefreshServices();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [processorAddress, setProcessorAddress] = useState("");
  const [registeringProcessor, setRegisteringProcessor] = useState(false);

  const addProcessor = async (event: FormEvent) => {
    event.preventDefault();
    setRegisteringProcessor(true);
    try {
      const { processor } = await createProcessorEndpoint({ base_url: processorAddress.trim() });
      await refresh();
      navigate(processorDetailsPath(processor.id, true) + (intake ? "?from=intake" : ""));
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not add the service.");
    } finally {
      setRegisteringProcessor(false);
    }
  };

  return <>
    <Button size="small" variant="outlined" color="secondary" onClick={() => { setError(""); setOpen(true); }}
      sx={{ textTransform: "none" }}>Register a processor service</Button>
    <Dialog open={open} onClose={registeringProcessor ? undefined : () => setOpen(false)} fullWidth maxWidth="sm">
      <form onSubmit={addProcessor}>
        <DialogTitle>Register a processor service</DialogTitle>
        <DialogContent>
          <TextField fullWidth margin="normal" size="small" label="Running processor URL" type="url" required value={processorAddress}
            onChange={event => setProcessorAddress(event.target.value)} />
          {error && <Alert severity="error">{error}</Alert>}
        </DialogContent>
        <DialogActions>
          <Button disabled={registeringProcessor} onClick={() => setOpen(false)}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={registeringProcessor}>Discover and register</Button>
        </DialogActions>
      </form>
    </Dialog>
  </>;
}

export function ServiceControls({ data }: { data: SetupSummary }) {
  const refreshSetup = useRefreshServices();
  const { hash, key } = useLocation();
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    if (hash === "#service-controls") {
      setExpanded(true);
      document.getElementById("service-controls")?.scrollIntoView({ block: "start" });
    }
  }, [hash, key]);
  const [notice, setNotice] = useState<{ text: string; severity: AlertColor }>();
  const notify = (text: string, severity: AlertColor = "success") => setNotice({ text, severity });
  const [serviceBusy, setServiceBusy] = useState<string | null>(null);
  const [serviceLogs, setServiceLogs] = useState<{ title: string; lines: string[] } | null>(null);
  const runServiceAction = async (service: ManagedCapabilityService, action: "start" | "stop" | "restart") => {
    setServiceBusy(service.id);
    notify(`${service.display_name}: ${action} in progress…`, "info");
    try {
      const result = await controlCapabilityService(service.id, action);
      if (result.status === "failed") throw new Error(`${service.display_name}: ${result.detail || "service failed to start. Open Logs for details."}`);
      notify(`${service.display_name}: ${action} completed.`);
      await refreshSetup();
    } catch (error) {
      notify(error instanceof Error ? error.message : `${service.display_name}: action failed.`, "error");
    } finally {
      setServiceBusy(null);
    }
  };

  const showLogs = async (service: ManagedCapabilityService) => {
    try {
      const result = await getCapabilityServiceLogs(service.id);
      setServiceLogs({ title: service.display_name, lines: result.lines });
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load service logs.", "error");
    }
  };

  return <>
    {notice && <Alert severity={notice.severity} onClose={() => setNotice(undefined)}>{notice.text}</Alert>}
    <Accordion id="service-controls" variant="outlined" disableGutters expanded={expanded} onChange={(_, open) => setExpanded(open)}>
      <AccordionSummary expandIcon={<ExpandMoreIcon />}>
        <Typography fontWeight={700}>Service controls and logs</Typography>
      </AccordionSummary>
      <AccordionDetails>
        <Stack divider={<Divider flexItem />}>
          {!data.service_control_available && <Alert severity="info">This deployment reports health only. Start and stop services through the launcher.</Alert>}
          {data.services.map(service => <ServiceRow key={service.id} service={service} busy={serviceBusy === service.id}
            onAction={action => void runServiceAction(service, action)}
            onLogs={data.service_control_available ? () => void showLogs(service) : undefined} />)}
        </Stack>
      </AccordionDetails>
    </Accordion>
    <Dialog open={Boolean(serviceLogs)} onClose={() => setServiceLogs(null)} fullWidth maxWidth="md">
      <DialogTitle>{serviceLogs?.title} logs</DialogTitle>
      <DialogContent>
        <Box component="pre" sx={{ bgcolor: "grey.950", color: "grey.100", p: 1.5, borderRadius: 1,
          maxHeight: 420, overflow: "auto", whiteSpace: "pre-wrap", fontSize: "0.75rem" }}>
          {serviceLogs?.lines.join("\n") || "No recent output."}
        </Box>
      </DialogContent>
      <DialogActions><Button onClick={() => setServiceLogs(null)}>Close</Button></DialogActions>
    </Dialog>
  </>;
}
