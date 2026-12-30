import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { ToolHistory } from "../../../components/discovery/ToolHistory";
import { ToolTitle } from "../../../components/workbench/ToolWorkspace";
import { LibraryViews } from "../components/LibraryViews";
import { Stack } from "@mui/material";
import { ScopeOverviewPanel } from "../../../components/discovery/ScopeOverviewPanel";
import { useSearchParams } from "react-router-dom";

export function LibraryOverviewPage() {
  const [params] = useSearchParams();
  return <LibraryViews analyze header={picker =>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
      <ToolTitle title="Analyze Library" icon="insights" help="Review file properties from a scan or processed library. Inferred metadata comes from document text. Select a value to inspect the supporting files." />
      {picker}
      {(!params.get("scan") || params.get("scan") === "processed") && <ProcessingOptions />}
      <ToolHistory tool="overview" />
    </Stack>}>
    <ScopeOverviewPanel scope={{ scope_type: "root" }} />
  </LibraryViews>;
}
