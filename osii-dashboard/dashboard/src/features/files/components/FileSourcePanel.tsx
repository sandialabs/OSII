import OpenInNewOutlinedIcon from "@mui/icons-material/OpenInNewOutlined";
import { pageBoundingRegions, type OcrHit } from "../../../domain/textGrounding";
// src/features/files/components/FileSourcePanel.tsx
import { lazy, Suspense, useEffect, useState } from "react";
import {
  Alert,
  Box,
  Button,
  IconButton,
  Tooltip,
  CircularProgress,
  Stack,
  Typography,
} from "@mui/material";
import CropFreeOutlined from "@mui/icons-material/CropFreeOutlined";
import { ScrollDocument, OriginalLink } from "./ScrollDocument";
import { InvalidPDFException, MissingPDFException, UnexpectedResponseException } from "pdfjs-dist";

import { useObject } from "../../../hooks/useObject";
import { usePdfDocument } from "../../../hooks/usePdfDocument";
import type { ManifestRecord } from "../../../api/types";
import { PdfPageViewer, BoundingRegionOverlay } from "./PdfPageViewer";
import { getObjectSourceUrl } from "../../../api/source";

const OfficePreview = lazy(() => import("./OfficePreview"));
const CsvPreview = lazy(() => import("./CsvPreview"));

type FileSourcePanelProps = {
  fileId: string;
  filename?: string;
  mime: string | null;
  page?: number | null;
  onPageChange?: (page: number) => void;
  compact?: boolean;
  segments?: ManifestRecord[];
  hit?: OcrHit;
};

export function FileSourcePanel({
  fileId,
  filename = "",
  mime,
  page = null,
  onPageChange,
  compact = false,
  segments = [],
  hit,
}: FileSourcePanelProps) {
  const sourceUrl = getObjectSourceUrl(fileId);

  const ext = filename.split(".").pop()?.toLowerCase();
  const kind = mime?.split(";")[0].toLowerCase();
  const docx = ext === "docx" || kind?.endsWith(".wordprocessingml.document");
  const pptx = ext === "pptx" || kind?.endsWith(".presentationml.presentation");
  const tsv = ext === "tsv" || kind === "text/tab-separated-values";
  if (docx || pptx || tsv || ext === "csv" || kind === "text/csv") {
    return <Suspense fallback={<CircularProgress size={24} />}>
      {docx || pptx ? <OfficePreview key={fileId} url={sourceUrl} compact={compact} slides={!!pptx}
        page={page ?? 1} onPageChange={onPageChange} /> : <CsvPreview key={fileId} url={sourceUrl} compact={compact} tsv={tsv} />}
    </Suspense>;
  }
  if (mime === "application/pdf" || ext === "pdf") {
    return (
      <PdfSourcePanel key={fileId}
        fileId={fileId}
        sourceUrl={sourceUrl}
        page={page}
        onPageChange={onPageChange}
        compact={compact}
        segments={segments}
        hit={hit}
      />
    );
  }

  if (mime?.startsWith("image/")) return <ImageSourcePanel sourceUrl={sourceUrl} segments={segments} hit={hit} compact={compact} />;

  return (
    <Stack spacing={1.25}>
      <Button
        variant="contained"
        component="a"
        href={sourceUrl}
        target="_blank"
        rel="noreferrer"
        startIcon={<OpenInNewOutlinedIcon />}
        sx={{ alignSelf: "flex-start" }}
      >
        Open Original File
      </Button>
    </Stack>
  );
}

function PdfSourcePanel({
  fileId,
  sourceUrl,
  page,
  onPageChange,
  compact,
  segments,
  hit,
}: {
  fileId: string;
  sourceUrl: string;
  page?: number | null;
  onPageChange?: (page: number) => void;
  compact: boolean;
  segments: ManifestRecord[];
  hit?: OcrHit;
}) {
  const { pdf, isLoading, error, retry } = usePdfDocument(sourceUrl);
  const denied = error instanceof UnexpectedResponseException && error.status === 403;
  const unavailable = denied || error instanceof MissingPDFException;
  const { data: object } = useObject(fileId, unavailable);
  const sourcePath = object?.meta?.meta?.source_path || object?.meta?.file.source_relpath;
  const [showBoundingBoxes, setShowBoundingBoxes] = useState(compact && !hit);

  if (isLoading) {
    return (
      <Stack direction="row" spacing={2} alignItems="center">
        <CircularProgress size={24} />
        <Typography>Loading PDF…</Typography>
      </Stack>
    );
  }

  if (error) {
    let message = `Could not open the PDF preview. ${error.message}`;
    if (denied) {
      message = "OSII can’t read this PDF. Give the app that started OSII permission to read the folder, then retry.";
    } else if (unavailable) {
      message = "Original file unavailable. Reconnect the drive or restore the file, then retry.";
    } else if (error instanceof InvalidPDFException) {
      message = "The original could not be read as a PDF.";
    } else if (error instanceof UnexpectedResponseException && error.status === 409) {
      message = "The original has changed. Process the updated file before previewing it.";
    }
    return (
      <Alert
        severity="error"
        sx={{ "& .MuiAlert-message": { minWidth: 0 } }}
        action={<Button color="inherit" size="small" onClick={retry}>Retry</Button>}
      >
        {message}
        {unavailable && sourcePath && (
          <Typography component="div" variant="body2" sx={{ mt: 0.5, overflowWrap: "anywhere" }}>
            Recorded location <code>{sourcePath}</code>
          </Typography>
        )}
      </Alert>
    );
  }

  if (!pdf) {
    return <Alert severity="info">PDF could not be loaded.</Alert>;
  }

  return <ScrollDocument name="Page" count={pdf.numPages} page={page ?? 1} compact={compact}
    onPageChange={onPageChange}
    actions={current => <SourceActions sourceUrl={sourceUrl}
      canShowBoxes={pageBoundingRegions(segments, current, hit).length > 0}
      boxes={showBoundingBoxes} onToggle={() => setShowBoundingBoxes(!showBoundingBoxes)} />}
    render={number => {
      const regions = showBoundingBoxes || hit?.page === number ? pageBoundingRegions(segments, number, hit) : [];
      return <PdfPageViewer pdf={pdf} pageNumber={number} width={compact ? 680 : 900}
        regions={showBoundingBoxes ? regions : regions.filter(region => region.highlighted)} />;
    }} />;
}

function ImageSourcePanel({ sourceUrl, segments, hit, compact }: { sourceUrl: string; hit?: OcrHit; segments: ManifestRecord[]; compact: boolean }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [sourceUrl]);
  const [boxes, setBoxes] = useState(compact && !hit);
  const regions = pageBoundingRegions(segments, 1, hit);
  return <Stack spacing={1}>
    <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
      {compact && <Typography fontWeight={600}>Source image</Typography>}
      <SourceActions sourceUrl={sourceUrl} canShowBoxes={regions.length > 0}
        boxes={boxes} onToggle={() => setBoxes(!boxes)} />
    </Stack>
    {failed ? <Alert severity="info">This image format cannot be previewed here. Open the original file.</Alert> : <Box sx={{ overflow: "auto", maxHeight: "68vh" }}>
      <Box sx={{ position: "relative", width: 900, mx: "auto", maxWidth: "100%", lineHeight: 0 }}>
        <img src={sourceUrl} alt="Original source" onError={() => setFailed(true)} style={{ display: "block", width: "100%", height: "auto" }} />
        <BoundingRegionOverlay regions={boxes ? regions : regions.filter(region => region.highlighted)} />
      </Box>
    </Box>}
  </Stack>;
}

function SourceActions({ sourceUrl, canShowBoxes, boxes, onToggle }: {
  sourceUrl: string; canShowBoxes: boolean; boxes: boolean; onToggle: () => void;
}) {
  return <Stack direction="row" sx={{ ml: "auto" }}>
    {canShowBoxes && <Tooltip title={boxes ? "Hide OCR boxes" : "Show OCR boxes"}>
      <IconButton aria-label="OCR boxes" aria-pressed={boxes} size="small" color={boxes ? "primary" : "default"} onClick={onToggle}>
        <CropFreeOutlined fontSize="small" />
      </IconButton>
    </Tooltip>}
    <OriginalLink url={sourceUrl} />
  </Stack>;
}
