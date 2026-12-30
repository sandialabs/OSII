import { Button, MenuItem, Paper, Stack, TextField, Typography } from "@mui/material";
import { buildFileRoute } from "../../utils/routes";
import { Visualization } from "./AnswerPanels";
import type { Panel } from "./answers";

const categories = [
  {name: "Essential characteristics", page: 6, entries: [
    "On-demand self-service", "Broad network access", "Resource pooling", "Rapid elasticity", "Measured service",
  ]},
  {name: "Service models", page: 6, entries: [
    "Software as a Service (SaaS)", "Platform as a Service (PaaS)", "Infrastructure as a Service (IaaS)",
  ]},
  {name: "Deployment models", page: 7, entries: ["Private cloud", "Community cloud", "Public cloud", "Hybrid cloud"]},
];

export function ExampleDashboard({ document, layout, onChange }: {
  document: string;
  layout: {category: string; tableFirst: boolean};
  onChange: (layout: {category: string; tableFirst: boolean}) => void;
}) {
  const groups = categories.filter(group => !layout.category || group.name === layout.category);
  const source = (page: number) => ({
    href: buildFileRoute({fileId: document, page}), label: `Example PDF · page ${page}`, quote: "",
  });
  const chart: Panel = {
    kind: "bar", title: "Terms by category", measure: "Terms", note: "Counts come from the terms listed in the example PDF.",
    points: groups.map(group => ({label: group.name, value: group.entries.length, note: "", source: source(group.page)})),
  };
  const table: Panel = {
    kind: "table", title: "Terms and sources", columns: ["Category", "Term"],
    rows: groups.flatMap(group => group.entries.map(term => ({
      cells: [group.name, term], source: source(term.startsWith("Infrastructure as") ? 7 : group.page),
    }))),
  };
  const first = layout.tableFirst ? table : chart;
  const second = layout.tableFirst ? chart : table;
  return <Stack spacing={1.25}>
    <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
      <Typography component="h2" variant="h6" sx={{mr: "auto"}}>Cloud computing at a glance</Typography>
      <TextField select size="small" label="Example category" value={layout.category}
        onChange={event => onChange({...layout, category: event.target.value})}>
        <MenuItem value="">All categories</MenuItem>
        {categories.map(category => <MenuItem key={category.name} value={category.name}>{category.name}</MenuItem>)}
      </TextField>
      <Button size="small" color="secondary" onClick={() => onChange({...layout, tableFirst: !layout.tableFirst})}>
        {layout.tableFirst ? "Show chart first" : "Show table first"}
      </Button>
    </Stack>
    {[first, second].map(panel => <Paper key={panel.kind} variant="outlined" sx={{p: 1.5}}>
      <Typography component="h3" variant="subtitle1" fontWeight={700}>{panel.title}</Typography>
      <Visualization panel={panel} />
    </Paper>)}
  </Stack>;
}
