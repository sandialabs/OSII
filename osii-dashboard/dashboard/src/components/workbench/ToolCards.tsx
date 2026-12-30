import { Box, Card, CardActionArea, Stack, Typography, type SvgIcon } from "@mui/material";
import { Link } from "react-router-dom";
import { workbenchIcons } from "../../app/layout/workbenchNavigation";
import type { documentTools, ToolAvailability } from "../../domain/workbench";

export type ToolCard = {
  path: string;
  label: string;
  description: string;
  icon: typeof SvgIcon;
  unavailable?: string;
};

export function libraryCard(tool: (typeof documentTools)[number], state?: ToolAvailability, error?: boolean): ToolCard {
  return { path: tool.path, label: tool.label, description: tool.description, icon: workbenchIcons[tool.icon],
    unavailable: error ? "Readiness unavailable" : state?.enabled ? undefined : state?.reason || "Checking readiness…" };
}

export function ToolCards({ tools, color = "primary.dark" }: { tools: ToolCard[]; color?: string }) {
  return <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 280px), 1fr))", gap: 1 }}>
    {tools.map(({ path, label, description, icon: Icon, unavailable }) =>
      <Card key={path} variant="outlined" sx={{ bgcolor: unavailable ? "action.disabledBackground" : "background.paper",
        "&:hover": unavailable ? undefined : { borderColor: color } }}>
        <CardActionArea component={Link} to={path} aria-label={label} aria-description={unavailable || description} disabled={!!unavailable} aria-disabled={!!unavailable}
          sx={{ display: "flex", justifyContent: "flex-start", alignItems: "flex-start", height: "100%", p: 1.25, gap: 1.25 }}>
          <Icon sx={{ mt: 0.15, color: unavailable ? "text.disabled" : color }} />
          <Stack sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
            <Typography fontWeight={700} sx={{ lineHeight: 1.35, color: unavailable ? "text.secondary" : "text.primary" }}>{label}</Typography>
            <Typography variant="body2" color="text.secondary" title={description}
              sx={{ display: "-webkit-box", WebkitLineClamp: unavailable ? undefined : 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>{unavailable || description}</Typography>
          </Stack>
        </CardActionArea>
      </Card>)}
  </Box>;
}
