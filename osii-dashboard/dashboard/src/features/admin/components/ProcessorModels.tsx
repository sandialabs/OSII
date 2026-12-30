import { useState } from "react";
import { Alert, Box, Button, Menu, MenuItem, Stack, Typography } from "@mui/material";
import Check from "@mui/icons-material/Check";
import ExpandMore from "@mui/icons-material/ExpandMore";
import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiJson } from "../../../api/client";
import type { ProcessorModels as ModelList, ProcessorModelChoice } from "../../../api/types";
import { useRefreshServices } from "./ServiceControls";

const labels: Record<string, string> = { chat: "Writing", synthesis: "Writing", embedding: "Search" };

function ModelPicker({ name, role, choice, options, disabled, onChange }: {
  name: string; role: string; choice: ProcessorModelChoice; options: ModelList["options"];
  disabled: boolean; onChange: (alias: string) => void;
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const selected = choice.selected;
  const current = options[choice.active];
  const missing = !choice.disabled && !current && (Boolean(selected) || (!choice.optional && !choice.startup));
  const source = missing && selected ? "Unavailable" : choice.disabled ? "Off" : selected ? "Override"
    : choice.default ? "Default" : choice.inherited ? "Automatic" : choice.startup ? "Startup" : "";
  const roleLabel = labels[role] ?? role;
  const description = (alias: string) => {
    const option = options[alias];
    if (!option) return alias;
    const duplicate = choice.choices.some(other => other !== alias && options[other]?.model === option.model
      && options[other]?.provider === option.provider);
    return [option.model, option.provider, duplicate && alias].filter(Boolean).join(" · ");
  };
  const title = current ? description(choice.active) : selected || choice.startup || (choice.optional ? "Optional" : "Choose a model");
  const entry = (alias: string, label: string) => {
    const checked = !choice.disabled && selected === alias;
    return <MenuItem key={alias} selected={checked} role="menuitemradio" aria-checked={checked}
      sx={{ whiteSpace: "normal", overflowWrap: "anywhere", gap: 1, fontSize: 14 }}
      onClick={() => { setAnchor(null); if (!checked) onChange(alias); }}>
      <Check color="secondary" fontSize="small" sx={{ visibility: checked ? "visible" : "hidden" }} />
      {label}
    </MenuItem>;
  };
  return <>
    <Button color={missing ? "warning" : "secondary"} size="small" disabled={disabled}
      aria-label={[`${roleLabel} model for ${name}`, title, source].filter(Boolean).join(" · ")} aria-haspopup="menu" aria-expanded={Boolean(anchor)}
      onClick={event => setAnchor(event.currentTarget)} endIcon={<ExpandMore />}
      sx={{ alignSelf: "start", maxWidth: "100%", textTransform: "none", py: .25, px: .75,
        bgcolor: missing ? "#fff3de" : selected ? "#eeecfb" : "#edf6f7", color: missing ? "#874900" : selected ? "#4e398c" : "secondary.main",
        textAlign: "left", lineHeight: 1.5, "& .MuiButton-endIcon": { ml: .25, mr: 0 } }}>
      <Box component="span" sx={{ overflowWrap: "anywhere" }}>
        <strong>{roleLabel}</strong> · {title}{source && <Box component="span" sx={{ ml: 1, fontSize: 12, fontWeight: 700 }}>{source}</Box>}
      </Box>
    </Button>
    <Menu open={Boolean(anchor)} anchorEl={anchor} onClose={() => setAnchor(null)}
      anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
      slotProps={{ paper: { sx: { maxWidth: "min(460px, 95vw)" } }, list: { "aria-label": roleLabel + " model" } }}>
      {entry("", choice.inherited ? `Use ${choice.default ? "default" : "automatic"} · ${description(choice.inherited)}`
        : choice.startup ? "Use startup model · " + choice.startup : selected ? "Reset override" : "Follow Intake default")}
      {choice.choices.length > 0 && <Typography component="li" variant="caption" color="text.secondary"
        sx={{ pl: 2, pt: 1, borderTop: 1, borderColor: "divider" }}>Use only for this processor</Typography>}
      {choice.choices.map(alias => entry(alias, description(alias)))}
      <MenuItem component={Link} to="/intake/advanced#models" sx={{ fontSize: 14, color: "secondary.main" }}>
        Manage model connections
      </MenuItem>
    </Menu>
  </>;
}

export function ProcessorModels({ id, name, models, disabled = false }: {
  id: string; name?: string; models?: ModelList; disabled?: boolean;
}) {
  const refresh = useRefreshServices();
  const save = useMutation({
    mutationFn: (change: Record<string, string>) => apiJson(`/api/admin/processors/${encodeURIComponent(id)}/models`,
      { method: "PUT", json: change }),
    onSuccess: refresh,
  });
  const roles = models?.assignments[id];
  if (!models || !roles) return null;
  return <Stack gap={.5} mt={.5} alignItems="start">
    {Object.entries(roles).map(([role, choice]) => <ModelPicker key={role} name={name || id} role={role} choice={choice}
      options={models.options} disabled={disabled || save.isPending}
      onChange={alias => save.mutate({ [role]: alias })} />)}
    {save.isPending && <Typography role="status" variant="caption">Saving model…</Typography>}
    {save.error && <Alert severity="error" onClose={() => save.reset()}>{save.error.message}</Alert>}
  </Stack>;
}
