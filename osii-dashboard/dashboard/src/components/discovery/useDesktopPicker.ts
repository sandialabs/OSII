import { useEffect, useRef, useState } from "react";
import { apiJson, ApiError } from "../../api/client";
import type { PickedFile } from "../../domain/fileSelection";

type Selections = {
  folder: { path: string | null };
  files: { files: PickedFile[]; skipped: { path: string; reason: string }[]; directory: string | null };
};

export function useDesktopPicker<K extends keyof Selections>(kind: K, onPicked: (result: Selections[K]) => void, inLibrary = false) {
  const [browser, setBrowser] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);

  const openBrowser = () => { setError(""); setBrowser(true); };
  // Only an explicit click opens a system dialog, including in React StrictMode.
  const choose = async () => {
    if (pending.current) return;
    setError("");
    if (!["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname)) {
      setBrowser(true);
      return;
    }
    const controller = new AbortController();
    pending.current = controller;
    setWaiting(true);
    try {
      const result = await apiJson<Selections[K]>(`/api/browse/choose-${kind}`, {
        method: "POST", signal: controller.signal,
        headers: { "X-OSII-Dialog": kind, ...(inLibrary ? { "X-OSII-Picker-Scope": "library" } : {}) },
      });
      if (controller.signal.aborted) return;
      if (!result || typeof result !== "object") setBrowser(true);
      else onPicked(result);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof ApiError && [403, 404, 405, 503].includes(err.status)) setBrowser(true);
      else setError((err as Error).message);
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setWaiting(false);
    }
  };

  return {
    choose, waiting, error, clearError: () => setError(""),
    browser, openBrowser, closeBrowser: () => setBrowser(false),
  };
}
