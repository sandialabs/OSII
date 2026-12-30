import { useState, type ReactNode } from "react";
import { Box, IconButton, Paper, Popover, Stack, Typography, type SvgIcon } from "@mui/material";
import { HelpOutline, Inventory2Outlined, SourceOutlined } from "@mui/icons-material";
import { workbenchIcons } from "../../app/layout/workbenchNavigation";

export function ToolTitle({ title, icon, help }: {
  title: string; icon?: keyof typeof workbenchIcons; help?: ReactNode;
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const Icon = icon && workbenchIcons[icon];
  return <Stack direction="row" alignItems="center" gap={0.75}>
    {Icon && <Icon color="secondary" />}
    <Typography component="h1" variant="h5" fontWeight={750}>{title}</Typography>
    {help && <>
      <IconButton size="small" aria-label={"About " + title} aria-expanded={!!anchor}
        onClick={event => setAnchor(event.currentTarget)}><HelpOutline fontSize="small" /></IconButton>
      <Popover open={!!anchor} anchorEl={anchor} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "left" }}>
        <Typography component="div" variant="body2" sx={{ p: 1.75, maxWidth: 360 }}>{help}</Typography>
      </Popover>
    </>}
  </Stack>;
}

function Section({ title, icon: Icon, children }: { title: string; icon: typeof SvgIcon; children: ReactNode }) {
  return <Paper component="section" aria-label={title} variant="outlined" sx={{ minWidth: 0 }}>
    <Stack direction="row" alignItems="center" gap={1} sx={{ px: 1.75, py: 1, borderBottom: 1, borderColor: "divider", bgcolor: "action.hover" }}>
      <Icon color="secondary" fontSize="small" /><Typography component="h2" fontWeight={700}>{title}</Typography>
    </Stack>
    <Stack spacing={1.5} sx={{ p: 1.75, overflowWrap: "anywhere" }}>{children}</Stack>
  </Paper>;
}

/** Keep the next action beside its saved result. Both belong to the selected source. */
export function ToolWorkspace({ source, controls, result, children }: {
  source: string; controls: ReactNode; result: string; children: ReactNode;
}) {
  return <Box sx={{ display: "grid", gap: 1.5, alignItems: "start",
    gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "minmax(300px, 2fr) minmax(0, 3fr)" } }}>
    <Section icon={SourceOutlined} title={source}>{controls}</Section>
    <Section icon={Inventory2Outlined} title={result}>{children}</Section>
  </Box>;
}
