import type { QueueActivity } from "../../api/queue";
import type { AnalysisData } from "./api";

export const waiting = (status: string) => ["queued", "pending"].includes(status);
export const active = (status: string) => waiting(status) || ["running", "pausing", "cancelling"].includes(status);

export function describeStep({ coverage, progress, review }: AnalysisData) {
  if (progress) {
    const { phase, completed, total } = progress;
    return total > 1 ? phase + " · " + completed + "/" + total + " groups complete" : phase;
  }
  if (review) return "Examining text · " + coverage.completed_batches + "/" + coverage.map_batches + " sections complete";
  if (coverage.completed_batches === coverage.map_batches) return "Combining structured evidence";
  return "Structured evidence · " + coverage.completed_batches + "/" + coverage.map_batches + " batches complete";
}

export function queueState(data: AnalysisData, activity?: QueueActivity) {
  const claimed = activity?.runs.some(run => run.run_id === data.run_id);
  const busy = activity?.runs.filter(run => run.run_id !== data.run_id) ?? [];
  const status = data.status;
  if (status === "paused") return "Paused";
  if (status === "pausing") return "Pausing after the current step";
  if (status === "cancelling") return "Cancelling after the current step";
  if (status === "cancelled") return "Cancelled";
  if (active(status) && activity && !activity.worker_available) return "Worker unavailable";
  if (claimed && waiting(status)) return "Starting analysis";
  if (waiting(status)) return busy.length ? "Queued · worker busy" : "Queued · waiting for a worker";
  return status === "running" ? "Running" : status;
}

export function duration(seconds: number) {
  const n = Math.max(0, Math.floor(seconds));
  return n < 60 ? n + "s" : n < 3600 ? Math.floor(n / 60) + "m " + n % 60 + "s"
    : Math.floor(n / 3600) + "h " + Math.floor(n % 3600 / 60) + "m";
}

// Avoid copying authorization headers or signed URLs from upstream errors.
export function safeDetail(message: string) {
  return message.replace(/(Bearer\s+)[^\s"',]+/gi, "$1[redacted]")
    .replace(/((?:api[_-]?key|access_token|token|password)["']?\s*[:=]\s*["']?)[^'"\s,&}]+/gi, "$1[redacted]")
    .replace(/(https?:\/\/[^\s/?]+\/[^\s?]*)\?[^\s"']+/gi, "$1?[redacted]");
}

export function guidance(message: string) {
  if (/\b429\b|rate limit/i.test(message)) return "The endpoint is rate limited. Wait before retrying.";
  if (/\b(401|403)\b|unauthorized/i.test(message)) return "Check the API key and model access in Services.";
  if (/\b402\b/.test(message)) return "Check the provider balance and spending limits.";
  if (/connection changed|scope input|membership changed|selected documents changed/i.test(message))
    return "Review the scope and model, then ask again.";
  if (/candidate passages|smaller collection|exceeds 4 MB/i.test(message)) return "Try a narrower question or collection.";
  if (/invalid .*reply|invalid response|output limit|structured output|unknown candidate/i.test(message))
    return "Check that the model supports structured answers and has enough output tokens.";
  if (/gateway|chat request|model connection|processor|timed out/i.test(message))
    return "Test the connection in Services.";
  if (/failed to fetch|networkerror|load failed/i.test(message)) return "Check that OSII-local is running.";
  return "";
}
