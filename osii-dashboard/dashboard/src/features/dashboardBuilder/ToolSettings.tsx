import AddOutlined from "@mui/icons-material/AddOutlined";
import CloseOutlined from "@mui/icons-material/CloseOutlined";
import { Box, Button, IconButton, MenuItem, Stack, TextField, Typography } from "@mui/material";
import { type Field, type FieldType, type Rule, type SavedTable, type Tool } from "./dashboard";

const types: Record<FieldType, string> = { string: "Text", number: "Number", boolean: "Yes or no", date: "Date" };
const operators: Record<Rule["operator"], string> = {
  equals: "Equals", contains: "Contains", at_most: "At most", at_least: "At least", is_empty: "Is empty",
};

function fieldKey(label: string) {
  return label.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+|_+$/g, "").slice(0, 40);
}

export function ToolSettings({ tool, table, onChange }: {
  tool: Tool;
  table?: SavedTable;
  onChange: (tool: Tool) => void;
}) {
  if (tool.kind === "summarize") return <TextField
    size="small" label="What should the summary cover?" value={tool.instruction}
    onChange={event => onChange({ ...tool, instruction: event.target.value })}
    multiline minRows={2} slotProps={{ htmlInput: { maxLength: 400 } }} fullWidth
  />;

  if (tool.kind === "filter") {
    const columns = table?.columns.filter(column => !column.key.startsWith("_")) ?? [];
    const update = (index: number, patch: Partial<Rule>) => {
      onChange({ ...tool, rules: tool.rules.map((rule, position) => position === index ? { ...rule, ...patch } : rule) });
    };
    return <Stack spacing={1.25}>
      <TextField size="small" label="Search text fields" value={tool.query} slotProps={{ htmlInput: { maxLength: 300 } }}
        onChange={event => onChange({ ...tool, query: event.target.value })} />
      {tool.rules.map((rule, index) => <Stack key={index} direction={{ xs: "column", sm: "row" }} spacing={1}>
        <TextField select size="small" label={`Field ${index + 1}`} value={rule.field} sx={{ flex: 1 }}
          onChange={event => update(index, { field: event.target.value })}>
          {rule.field && !columns.some(column => column.key === rule.field) && <MenuItem value={rule.field}>{rule.field}</MenuItem>}
          {columns.map(column => <MenuItem key={column.key} value={column.key}>{column.label}</MenuItem>)}
        </TextField>
        <TextField select size="small" label={`Operator ${index + 1}`} value={rule.operator} sx={{ minWidth: 125 }}
          onChange={event => update(index, { operator: event.target.value as Rule["operator"] })}>
          {Object.entries(operators).map(([key, label]) => <MenuItem key={key} value={key}>{label}</MenuItem>)}
        </TextField>
        <TextField size="small" label={`Value ${index + 1}`} value={rule.value} disabled={rule.operator === "is_empty"}
          onChange={event => update(index, { value: event.target.value })} sx={{ flex: 1 }}
          slotProps={{ htmlInput: { maxLength: 300 } }} />
        <IconButton aria-label={`Remove rule ${index + 1}`} onClick={() => onChange({
          ...tool, rules: tool.rules.filter((_, position) => index !== position),
        })}><CloseOutlined fontSize="small" /></IconButton>
      </Stack>)}
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1} alignItems={{ sm: "center" }}>
        <Button size="small" startIcon={<AddOutlined />} disabled={!columns.length || tool.rules.length >= 8}
          onClick={() => onChange({ ...tool, rules: [...tool.rules, { field: columns[0].key, operator: "equals", value: "" }] })}>Add rule</Button>
        {tool.rules.length > 1 && <TextField size="small" select label="Rules match" value={tool.match} sx={{ minWidth: 105 }}
          onChange={event => onChange({ ...tool, match: event.target.value as "all" | "any" })}>
          <MenuItem value="all">All</MenuItem><MenuItem value="any">Any</MenuItem>
        </TextField>}
        <TextField size="small" label="Label matching rows" value={tool.label} placeholder="Optional"
          onChange={event => onChange({ ...tool, label: event.target.value })} sx={{ flex: 1 }}
          slotProps={{ htmlInput: { maxLength: 100 } }} />
      </Stack>
    </Stack>;
  }

  const update = (index: number, patch: Partial<Field>) => {
    onChange({ ...tool, fields: tool.fields.map((field, position) => position === index ? { ...field, ...patch } : field) });
  };
  return <Stack spacing={1.25}>
    <Typography component="h3" variant="subtitle2">Fields to extract</Typography>
    {tool.fields.map((field, index) => <Box key={index} sx={{
      display: "grid", gridTemplateColumns: { xs: "1fr auto", sm: "minmax(105px, 1fr) 120px minmax(140px, 2fr) auto" },
      gap: 1, alignItems: "start",
    }}>
      <TextField size="small" label={`Field name ${index + 1}`} value={field.label}
        onChange={event => update(index, { label: event.target.value, key: fieldKey(event.target.value) })}
        slotProps={{ htmlInput: { maxLength: 100 } }} />
      <TextField size="small" select label={`Type ${index + 1}`} value={field.data_type}
        onChange={event => update(index, { data_type: event.target.value as FieldType })}
        sx={{ gridColumn: { xs: "1", sm: "auto" } }}>
        {Object.entries(types).map(([key, label]) => <MenuItem key={key} value={key}>{label}</MenuItem>)}
      </TextField>
      <TextField size="small" label={`Extraction instruction ${index + 1}`} value={field.instruction}
        onChange={event => update(index, { instruction: event.target.value })}
        slotProps={{ htmlInput: { maxLength: 300 } }} sx={{ gridColumn: { xs: "1", sm: "auto" } }}
        multiline maxRows={3} />
      <IconButton aria-label={`Remove field ${index + 1}`} disabled={tool.fields.length === 1}
        sx={{ gridColumn: { xs: 2, sm: "auto" }, gridRow: { xs: 1, sm: "auto" } }}
        onClick={() => onChange({ ...tool, fields: tool.fields.filter((_, position) => position !== index) })}>
        <CloseOutlined fontSize="small" />
      </IconButton>
    </Box>)}
    <Button size="small" startIcon={<AddOutlined />} disabled={tool.fields.length >= 8} sx={{ alignSelf: "start" }}
      onClick={() => onChange({ ...tool, fields: [...tool.fields, { key: "", label: "", data_type: "string", instruction: "" }] })}>Add field</Button>
  </Stack>;
}
