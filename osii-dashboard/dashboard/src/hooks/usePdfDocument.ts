import { useEffect, useState } from "react";
import * as pdfjsLib from "pdfjs-dist";
import pdfWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

type UsePdfDocumentResult = {
  pdf: pdfjsLib.PDFDocumentProxy | null;
  isLoading: boolean;
  error: Error | null;
  retry: () => void;
};

export function usePdfDocument(sourceUrl: string | null): UsePdfDocumentResult {
  const [pdf, setPdf] = useState<pdfjsLib.PDFDocumentProxy | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(Boolean(sourceUrl));
  const [error, setError] = useState<Error | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;

    setPdf(null);
    setIsLoading(Boolean(sourceUrl));
    setError(null);
    if (!sourceUrl) return;

    const task = pdfjsLib.getDocument({ url: sourceUrl, disableStream: true, disableAutoFetch: true });
    task.promise.then(loaded => {
      if (!cancelled) {
        setPdf(loaded);
        setIsLoading(false);
      }
    }).catch(err => {
      if (!cancelled) {
        setError(err instanceof Error ? err : new Error("Failed to load PDF."));
        setIsLoading(false);
      }
    });
    return () => {
      cancelled = true;
      void task.destroy();
    };
  }, [sourceUrl, attempt]);

  return { pdf, isLoading, error, retry: () => setAttempt(value => value + 1) };
}
