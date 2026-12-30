import { libraryCard, ToolCards } from "../../../components/workbench/ToolCards";
import { Alert, Box, Button, Card, CardActionArea, CardContent, LinearProgress, Stack, Typography } from "@mui/material";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { documentTools, primaryTools, toolboxTools } from "../../../domain/workbench";
import { useWorkbenchHome } from "../../../hooks/useWorkbenchHome";
import { dismissHomeSetup } from "../../../api/workbench";

export function WorkbenchHome({ setupPath, offlineIntakePath }: {
  setupPath: string;
  offlineIntakePath?: string;
}) {
  const home = useWorkbenchHome();
  const client = useQueryClient();
  const dismiss = useMutation({ mutationFn: dismissHomeSetup, onSuccess: () => client.invalidateQueries({ queryKey: ["workbench-home"] }) });
  const tile = (tool: (typeof documentTools)[number]) => {
    const state = home.isError || home.isPending ? undefined : home.data?.tools[tool.id];
    const enabled = state?.enabled === true;
    const reason = home.isError ? "Readiness unavailable — retry above" : state?.reason ?? "Checking readiness…";
    return <Card key={tool.id} variant="outlined" sx={{ borderColor: enabled ? "primary.main" : "divider", bgcolor: enabled ? "background.paper" : "action.disabledBackground", color: enabled ? "text.primary" : "text.secondary", height: "100%" }}>
      <CardActionArea component={Link} to={tool.path} disabled={!enabled} aria-disabled={!enabled} aria-describedby={!enabled ? `tool-${tool.id}-reason` : undefined} sx={{ height: "100%", alignItems: "stretch" }}>
        <CardContent sx={{ height: "100%", boxSizing: "border-box", display: "flex", gap: 1.5,
          flexDirection: "row", alignItems: "center" }}>
          <Box aria-hidden sx={{ fontSize: "2.25rem", lineHeight: 1, filter: enabled ? undefined : "grayscale(1)" }}>{tool.illustration}</Box>
          <Stack spacing={0.5}>
            <Typography variant="h6" fontWeight={700}>{tool.label}</Typography>
            <Typography variant="body2">{tool.description}</Typography>
            {!enabled && <Typography id={`tool-${tool.id}-reason`} variant="caption" color="text.secondary">{reason}</Typography>}
          </Stack>
        </CardContent>
      </CardActionArea>
    </Card>;
  };
  return <Stack spacing={2} sx={{ maxWidth: 1200, mx: "auto" }}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <Typography component="h1" id="workbench-title" variant="h4" fontWeight={750}>Welcome to OSII</Typography>
    </Stack>
    {home.isPending ? <Stack spacing={1}><LinearProgress aria-label="Checking tool readiness" /><Typography role="status">Checking what’s ready…</Typography></Stack> : null}
    {home.isError ? <Alert severity="warning" action={<Button onClick={() => void home.refetch()}>Retry</Button>}>Could not check tool readiness. Your library and settings are unchanged.</Alert> : null}
    {!home.isError && home.data?.setup.visible ? <Card variant="outlined" component="section" aria-labelledby="home-setup-title"><CardContent><Stack spacing={1.5}>
      <Typography id="home-setup-title" variant="h6" fontWeight={700}>Setup</Typography>
      <Typography>{offlineIntakePath
        ? "Start with a few documents. Connect a language model when you want generated answers or research reports."
        : "Connect models, then add documents."}</Typography>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
        {offlineIntakePath ? <>
          <Button component={Link} to={offlineIntakePath} variant="contained">Add documents offline</Button>
          <Button component={Link} to={setupPath} color="secondary">Open model setup</Button>
        </> : <Button component={Link} to={setupPath} variant="contained">Open Intake &amp; Setup</Button>}
        <Button disabled={dismiss.isPending} onClick={() => dismiss.mutate()}>Done with setup</Button>
      </Stack>
      {dismiss.isError ? <Alert severity="error">Could not save your choice. Please try again.</Alert> : null}
    </Stack></CardContent></Card> : null}
    <Box component="nav" aria-label="Library views" sx={{
      display: "grid", gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))" }, gap: 1.5,
    }}>
      {primaryTools.map(tool => tile(tool))}
    </Box>
    <Stack component="section" spacing={2} aria-labelledby="document-tools-title">
      <Stack direction="row" spacing={1} justifyContent="space-between" alignItems="center">
        <Typography component="h2" id="document-tools-title" variant="h5" fontWeight={700}>Toolbox</Typography>
        <Button component={Link} to="/tools" variant="outlined" size="small">Open Toolbox</Button>
      </Stack>
      <ToolCards tools={toolboxTools.map(tool => libraryCard(tool, home.data?.tools[tool.id], home.isError))} />
    </Stack>
  </Stack>;
}
