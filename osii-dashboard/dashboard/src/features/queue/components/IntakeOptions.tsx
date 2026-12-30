import { lazy, useEffect, type ReactNode } from "react";
import { Box, Button, Stack, Typography } from "@mui/material";
import ArrowBackOutlined from "@mui/icons-material/ArrowBackOutlined";
import ArrowForwardOutlined from "@mui/icons-material/ArrowForwardOutlined";
import AccountTreeOutlined from "@mui/icons-material/AccountTreeOutlined";
import ChecklistOutlined from "@mui/icons-material/ChecklistOutlined";
import HubOutlined from "@mui/icons-material/HubOutlined";
import MonitorHeartOutlined from "@mui/icons-material/MonitorHeartOutlined";
import TuneOutlined from "@mui/icons-material/TuneOutlined";
import { Link } from "react-router-dom";
import { ToolBoundary } from "../../../app/ToolBoundary";
import { useServiceTests } from "../../admin/serviceTests";

const Settings = lazy(() => import("../../admin/components/IntakeSettings").then(m => ({ default: m.IntakeSettings })));
const Services = lazy(() => import("../../admin/pages/ServicesPage"));
const Flows = lazy(() => import("../../admin/components/ProcessingFlows").then(m => ({ default: m.ProcessingFlows })));

const panels = [
  { id: "models", title: "Model connections", icon: HubOutlined },
  { id: "services", title: "Services", icon: MonitorHeartOutlined },
  { id: "flows", title: "Processing flows", icon: AccountTreeOutlined },
  { id: "readiness", title: "Readiness", icon: ChecklistOutlined },
  { id: "defaults", title: "Defaults", icon: TuneOutlined },
] as const;

export function intakePanel(hash: string) {
  return panels.find(panel => hash === "#" + panel.id || (panel.id === "services" && hash === "#service-controls"))?.id;
}

export function IntakeStep({ number, title, children }: { number: number; title: string; children?: ReactNode }) {
  return <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
    <Box aria-hidden sx={{ bgcolor: "#e1f1f4", color: "secondary.main", borderRadius: "50%", width: 26, lineHeight: "26px",
      textAlign: "center", fontWeight: 750, fontSize: 14 }}>{number}</Box>
    <Typography component="h2" variant="subtitle1" fontWeight={750}>{title}</Typography>
    {children}
  </Stack>;
}

export function IntakeUtilities() {
  return <Stack direction="row" flexWrap="wrap" gap={1}>
    {panels.filter(panel => panel.id === "readiness" || panel.id === "defaults").map(({ id, title, icon: Icon }) =>
      <Button key={id} size="small" component={Link} startIcon={<Icon />} to={"/intake/advanced#" + id}>{title}</Button>)}
  </Stack>;
}

export function ServiceStep() {
  const { tests } = useServiceTests();
  const samples = Object.values(tests);
  const passed = samples.filter(test => test.result?.ok).length;
  const failed = samples.filter(test => test.result?.ok === false).length;
  const running = samples.filter(test => test.running).length;
  return <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap" sx={{ bgcolor: "#f3fafb", px: 2, py: 1.5 }}>
    <Box flex="1 1 300px">
      <IntakeStep number={3} title="Services" />
      <Typography variant="body2" color="text.secondary" sx={{ pl: { sm: "34px" } }}>
        Test the processors and models you’ll use before choosing a flow.
      </Typography>
      {Boolean(passed || failed || running) && <Typography role="status" variant="body2" fontWeight={650}
        color={failed ? "error.main" : running ? "text.primary" : "success.dark"} sx={{ pl: { sm: "34px" } }}>
        Sample tests · {passed} passed · {failed} failed{running ? " · " + running + " running" : ""}
      </Typography>}
    </Box>
    <Button variant="outlined" color="secondary" component={Link} to="/intake/advanced#services"
      startIcon={<MonitorHeartOutlined />} endIcon={<ArrowForwardOutlined />}>Check services</Button>
  </Stack>;
}

export function IntakeOptions({ panel, onSelect }: { panel: (typeof panels)[number]["id"]; onSelect: (id: string) => void }) {
  useEffect(() => { if (window.location.hash !== "#service-controls") window.scrollTo(0, 0); }, [panel]);
  const next = panel === "models" ? "services" : panel === "services" ? "flows" : "";
  return <>
    <Stack direction="row" gap={1} flexWrap="wrap" component="nav" aria-label="Advanced options">
      <Button component={Link} size="small" to="/intake/advanced" startIcon={<ArrowBackOutlined />}>Intake &amp; Setup</Button>
      {panels.map(({ id, title, icon: Icon }) =>
        <Button key={id} size="small" color="secondary" component={Link} startIcon={<Icon />}
          variant={panel === id ? "contained" : "text"} aria-current={panel === id ? "page" : undefined}
          to={"/intake/advanced#" + id}>{title}</Button>)}
    </Stack>
    <ToolBoundary key={panel}>
      {panel === "services" ? <Services intake /> : panel === "flows" ? <Flows onSelect={onSelect} /> : <Settings panel={panel} />}
    </ToolBoundary>
    <Stack direction="row" justifyContent="flex-end" flexWrap="wrap" gap={1}>
      <Button component={Link} to="/intake/advanced">Back to intake</Button>
      {next && <Button component={Link} to={"/intake/advanced#" + next} variant="contained" color="secondary"
        endIcon={<ArrowForwardOutlined />}>{next === "services" ? "Check services" : "Choose a flow"}</Button>}
    </Stack>
  </>;
}
