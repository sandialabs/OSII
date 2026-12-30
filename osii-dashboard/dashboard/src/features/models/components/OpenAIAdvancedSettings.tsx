import { Box, MenuItem, Stack, TextField, Tooltip, Typography } from "@mui/material";
import HelpOutline from "@mui/icons-material/HelpOutline";
import type { OpenAISettings } from "../../../api/types";

type Field = {
  key: string;
  label: string;
  kind?: "integer" | "decimal" | "text" | "json";
  choices?: string[];
  min?: number;
  max?: number;
};

const limits: Field[] = [
  { key: "requests_per_second", label: "Requests / second", min: 1 },
  { key: "requests_per_minute", label: "Requests / minute", min: 1 },
  { key: "tokens_per_minute", label: "Estimated tokens / minute", min: 1 },
  { key: "requests_per_day", label: "Requests / day", min: 1 },
  { key: "tokens_per_day", label: "Estimated tokens / day", min: 1 },
  { key: "max_concurrent_requests", label: "Concurrent requests", min: 1, max: 1024 },
  { key: "wait_seconds", label: "Wait budget (seconds)", kind: "decimal", min: 0, max: 300 },
  { key: "max_retries", label: "Automatic retries", min: 0, max: 6 },
  { key: "retry_server_errors", label: "Retry transient server errors", choices: ["true", "false"] },
  { key: "retry_base_seconds", label: "Initial backoff (seconds)", kind: "decimal", min: 0.01, max: 60 },
  { key: "retry_max_seconds", label: "Maximum backoff (seconds)", kind: "decimal", min: 0.01, max: 300 },
];

const connection: Field[] = [
  { key: "connect_timeout_seconds", label: "Connect timeout (seconds)", kind: "decimal", min: 0.01, max: 60 },
  { key: "read_timeout_seconds", label: "Read timeout (seconds)", kind: "decimal", min: 0.01, max: 600 },
  { key: "organization", label: "OpenAI organization", kind: "text" },
  { key: "project", label: "OpenAI project", kind: "text" },
];

const chat: Field[] = [
  { key: "max_output_tokens", label: "Output token cap", min: 1, max: 2_000_000 },
  { key: "token_parameter", label: "Output token field", choices: ["max_tokens", "max_completion_tokens"] },
  { key: "temperature", label: "Temperature", kind: "decimal", min: 0, max: 2 },
  { key: "top_p", label: "Top P", kind: "decimal", min: 0, max: 1 },
  { key: "presence_penalty", label: "Presence penalty", kind: "decimal", min: -2, max: 2 },
  { key: "frequency_penalty", label: "Frequency penalty", kind: "decimal", min: -2, max: 2 },
  { key: "seed", label: "Seed" },
  { key: "reasoning_effort", label: "Reasoning effort", kind: "text" },
  { key: "verbosity", label: "Verbosity", choices: ["low", "medium", "high"] },
  { key: "service_tier", label: "Service tier", kind: "text" },
  { key: "store", label: "Provider storage", choices: ["true", "false"] },
  { key: "extra_json", label: "Additional chat request JSON", kind: "json" },
];

const embeddings: Field[] = [
  { key: "dimensions", label: "Dimensions", min: 1, max: 65_536 },
  { key: "extra_json", label: "Additional embedding request JSON", kind: "json" },
];

type Group = "limits" | "chat" | "embeddings";
type Value = string | number | boolean | undefined;

export function OpenAIAdvancedSettings({ value, onChange, disabled }: {
  value: OpenAISettings;
  onChange: (settings: OpenAISettings) => void;
  disabled: boolean;
}) {
  function renderFields(fields: Field[], group?: Group) {
    return <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", sm: "repeat(2, minmax(0, 1fr))" }, gap: 1.25, mt: 0.75 }}>
      {fields.map(({ key, label, kind = "integer", choices, min, max }) => {
        const current = group ? value[group]?.[key] : value[key] as Value;
        const update = (next: Value) => {
          if (group) onChange({ ...value, [group]: { ...value[group], [key]: next } });
          else onChange({ ...value, [key]: next });
        };
        if (choices) return <TextField key={key} size="small" select label={label} disabled={disabled}
          value={current === undefined ? "" : String(current)}
          onChange={event => update(event.target.value === "" ? undefined :
            choices[0] === "true" ? event.target.value === "true" : event.target.value)}>
          <MenuItem value="">Default</MenuItem>
          {choices.map(option => <MenuItem key={option} value={option}>{option}</MenuItem>)}
        </TextField>;
        const numeric = kind === "integer" || kind === "decimal";
        return <TextField key={key} size="small" label={label} disabled={disabled} value={current ?? ""}
          type={numeric ? "number" : "text"} multiline={kind === "json"} minRows={kind === "json" ? 2 : undefined}
          sx={kind === "json" ? { gridColumn: "1 / -1" } : undefined}
          inputProps={numeric ? { min, max, step: kind === "integer" ? 1 : "any" } : undefined}
          onChange={event => update(event.target.value === "" ? undefined :
            numeric ? Number(event.target.value) : event.target.value)} />;
      })}
    </Box>;
  }

  return <Box component="details">
    <Box component="summary" sx={{ cursor: "pointer", fontWeight: 650 }}>
      Advanced API settings
    </Box>
    <Stack spacing={1.5} sx={{ pt: 1 }}>
      <Box>
        <Stack direction="row" alignItems="center" gap={0.75}>
          <Typography variant="subtitle2">Rate limits and retries</Typography>
          <Tooltip title="Blank limits use provider limits alone. Token limits use estimates. A wait of zero fails immediately when the connection is busy.">
            <HelpOutline fontSize="small" tabIndex={0} aria-label="About rate limits" />
          </Tooltip>
        </Stack>
        {renderFields(limits, "limits")}
      </Box>
      <Box><Typography variant="subtitle2">Connection</Typography>{renderFields(connection)}</Box>
      <Box><Typography variant="subtitle2">Generation</Typography>{renderFields(chat, "chat")}</Box>
      <Box><Typography variant="subtitle2">Embeddings</Typography>{renderFields(embeddings, "embeddings")}</Box>
    </Stack>
  </Box>;
}
