import { useState } from "react";
import { Alert, Button, Divider, InputAdornment, LinearProgress, Stack, TextField, Typography } from "@mui/material";
import {
  AnalyticsOutlined, ArticleOutlined, AutoAwesomeOutlined, DataObjectOutlined, FindInPageOutlined,
  FormatListBulletedOutlined, ManageSearchOutlined, SearchOutlined, StorageOutlined, TableChartOutlined,
} from "@mui/icons-material";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { getToolCatalog, type ToolMethod } from "../../../api/tools";
import { libraryCard, ToolCards, type ToolCard } from "../../../components/workbench/ToolCards";
import { DASHBOARD_BUILDER_PATH, documentTools } from "../../../domain/workbench";
import { useWorkbenchHome } from "../../../hooks/useWorkbenchHome";
import { buildScopeProcessorRoute, READ_FILES_PATH, SEARCH_INDEX_PATH, SUGGEST_METADATA_PATH, SUMMARIZE_FILE_PATH } from "../../../utils/routes";
import { viewerPath } from "../../admin/recordLinks";

const fileTools: ToolCard[] = [
  { label: "Read files", path: READ_FILES_PATH, icon: FindInPageOutlined, description: "Extract missing text from originals." },
  { label: "Create a summary", path: SUMMARIZE_FILE_PATH, icon: ArticleOutlined, description: "Save a summary for one file." },
  { label: "Suggest metadata", path: SUGGEST_METADATA_PATH, icon: AutoAwesomeOutlined, description: "Infer titles, authors, dates and more." },
  { label: "Search index", path: SEARCH_INDEX_PATH, icon: ManageSearchOutlined, description: "Index saved text for semantic search." },
];

function processorCard(method: ToolMethod): ToolCard {
  const table = method.outputs?.includes("table");
  const analysis = method.operation === "analysis";
  const description = method.description?.split(/(?<=\.)\s+/)[0].trim() ||
    (method.inputs?.includes("table") ? "Analyze columns in a saved table."
    : table ? "Build a table from extracted text."
    : analysis ? "Save findings from extracted text." : "Save results from document text.");
  return { label: method.label, path: buildScopeProcessorRoute(method.id), description,
    icon: analysis ? AnalyticsOutlined : table ? TableChartOutlined :
      method.outputs?.length ? DataObjectOutlined : FormatListBulletedOutlined };
}

export function ToolsPage() {
  const [filter, setFilter] = useState("");
  const home = useWorkbenchHome();
  const catalog = useQuery({ queryKey: ["tool-catalog"], queryFn: getToolCatalog, staleTime: 30_000 });
  const methods = (catalog.data?.methods ?? []).filter(method =>
    method.execution === "scope" && !["wiki.write", "metadata.suggest"].includes(method.action));
  const library = documentTools.map(tool => ({ ...libraryCard(tool, home.data?.tools[tool.id], home.isError), id: tool.id }));
  const groups = [
    { name: "Explore", color: "primary.dark", tools: library.filter(tool => !["create-collections", "wiki", "research", "ocr"].includes(tool.id)) },
    { name: "Create & organize", color: "secondary.main", tools: library.filter(tool => ["create-collections", "wiki", "research"].includes(tool.id)) },
    { name: "Process files", color: "success.main", tools: [fileTools[0], ...library.filter(tool => tool.id === "ocr"), ...fileTools.slice(1)] },
    { name: "Extract evidence & lists", color: "info.dark", tools: methods.filter(method => method.operation !== "analysis").map(processorCard) },
    { name: "Analysis", color: "warning.main", tools: [
      { label: "Build a Dashboard", path: DASHBOARD_BUILDER_PATH, icon: AnalyticsOutlined, description: "Create an interactive dashboard from saved data." },
      ...methods.filter(method => method.operation === "analysis").map(processorCard),
    ] },
  ].map(group => ({ ...group, tools: group.tools.filter(tool =>
    (tool.label + " " + tool.description).toLowerCase().includes(filter.trim().toLowerCase())) })).filter(group => group.tools.length);
  return <Stack spacing={1.5} sx={{ maxWidth: 1320, mx: "auto" }}>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
      <Typography component="h1" variant="h5" fontWeight={750} mr="auto">Toolbox</Typography>
      <TextField type="search" size="small" placeholder="Find a tool" inputProps={{ "aria-label": "Find a tool" }}
        value={filter} onChange={event => setFilter(event.target.value)}
        InputProps={{ startAdornment: <InputAdornment position="start"><SearchOutlined fontSize="small" /></InputAdornment> }} />
      <Button component={Link} to={viewerPath} startIcon={<StorageOutlined />} color="secondary" variant="outlined" sx={{ textTransform: "none" }}>Data Viewer</Button>
    </Stack>
    {home.isError && <Alert severity="warning" action={<Button onClick={() => void home.refetch()}>Retry</Button>}>Could not check tool readiness.</Alert>}
    {groups.map(({ name, color, tools }) => <Stack key={name} component="section" aria-label={name} spacing={0.75}>
      <Stack direction="row" alignItems="center" gap={1}>
        <Typography component="h2" fontWeight={750}>{name}</Typography><Divider sx={{ flex: 1 }} />
      </Stack>
      <ToolCards tools={tools} color={color} />
    </Stack>)}
    {!groups.length && catalog.isSuccess && <Typography color="text.secondary">No matching tools.</Typography>}
    {catalog.isPending && <LinearProgress aria-label="Loading processor tools" />}
    {catalog.isError && <Alert severity="warning" action={<Button onClick={() => void catalog.refetch()}>Retry</Button>}>Could not load registered processors.</Alert>}
  </Stack>;
}
