// src/features/files/components/PdfPageViewer.tsx
import { useEffect, useRef, useState } from "react";
import { Alert, Box, Button } from "@mui/material";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";

type PdfPageViewerProps = {
  pdf: PDFDocumentProxy;
  pageNumber: number;
  width?: number;
  regions?: PdfBoundingRegion[];
};

export type PdfBoundingRegion = {
  bbox: [number, number, number, number];
  text?: string | null;
  confidence?: number | null;
  highlighted?: boolean;
};

export function PdfPageViewer({
  pdf,
  pageNumber,
  width = 760,
  regions = [],
}: PdfPageViewerProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const highlight = regions.find(region => region.highlighted)?.bbox.join(",");
  useEffect(() => {
    let cancelled = false;
    let renderTask: RenderTask | null = null;
    let release: (() => void) | undefined;

    async function renderPage() {
      const page = await pdf.getPage(pageNumber);
      if (cancelled) return;
      release = () => page.cleanup();
      const unscaledViewport = page.getViewport({ scale: 1 });
      const scale = width / unscaledViewport.width;
      const viewport = page.getViewport({ scale });

      const canvas = canvasRef.current;
      if (!canvas || cancelled) return;

      const context = canvas.getContext("2d");
      if (!context) return;

      canvas.width = Math.ceil(viewport.width);
      canvas.height = Math.ceil(viewport.height);

      renderTask = page.render({
        canvasContext: context,
        viewport,
      });

      await renderTask.promise;
    }

    void renderPage().catch(() => {
      if (!cancelled) setFailed(true);
    });

    return () => {
      cancelled = true;
      renderTask?.cancel();
      release?.();
    };
  }, [pdf, pageNumber, width, attempt]);

  // A search result can arrive after the canvas. Scroll once for a new hit.
  useEffect(() => {
    if (!highlight) return;
    const frame = requestAnimationFrame(() => canvasRef.current?.parentElement
      ?.querySelector("[data-ocr-hit]")?.scrollIntoView({ block: "nearest" }));
    return () => cancelAnimationFrame(frame);
  }, [highlight]);

  if (failed) return <Alert severity="warning" action={<Button onClick={() => {
    setFailed(false); setAttempt(n => n + 1);
  }}>Retry</Button>}>Could not draw page {pageNumber}.</Alert>;

  return (
    <Box
      sx={{
        width: "100%",
        display: "flex",
        justifyContent: "center",
        px: 1,
      }}
    >
      <Box
        sx={{
          position: "relative",
          width,
          maxWidth: "100%",
          lineHeight: 0,
          boxShadow: "0 1px 3px rgba(0,0,0,0.12)",
        }}
      >
        <canvas
          ref={canvasRef}
          width={width} height={Math.round(width * 1.29)}
          style={{
            display: "block",
            width: "100%",
            height: "auto",
            background: "#fff",
          }}
        />
        <BoundingRegionOverlay regions={regions} />
      </Box>
    </Box>
  );
}

export function BoundingRegionOverlay({ regions }: { regions: PdfBoundingRegion[] }) {
  return <>{regions.map((region, index) => {
          const [x1, y1, x2, y2] = region.bbox;
          return (
            <Box
              key={`${x1}-${y1}-${x2}-${y2}-${index}`}
              component="span"
              data-ocr-hit={region.highlighted || undefined}
              title={[
                region.text?.trim() || "OCR region",
                typeof region.confidence === "number"
                  ? `Confidence ${Math.round(region.confidence * 100)}%`
                  : null,
              ].filter(Boolean).join(" · ")}
              sx={{
                position: "absolute",
                left: `${x1 * 100}%`,
                top: `${y1 * 100}%`,
                width: `${Math.max(0, x2 - x1) * 100}%`,
                height: `${Math.max(0, y2 - y1) * 100}%`,
                border: region.highlighted ? "2px solid #92400e" : "2px solid rgba(220, 38, 38, 0.82)",
                backgroundColor: region.highlighted ? "rgba(250, 204, 21, 0.55)" : "rgba(239, 68, 68, 0.08)",
                zIndex: region.highlighted ? 1 : undefined,
                boxSizing: "border-box",
                pointerEvents: "auto",
              }}
            />
          );
        })}</>;
}
