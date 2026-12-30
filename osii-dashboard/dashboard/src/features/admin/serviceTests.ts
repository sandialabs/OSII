import { skipToken, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FlowTestAttempt } from "../../domain/processingFlowTests";
import type { Check } from "./serviceChecks";

// These are sample results for this library in this tab. Never refetch a paid test.
type Test = { running: boolean; result?: FlowTestAttempt };
type Tests = Record<string, Test>;
export const serviceTestsKey = ["service-tests"] as const;

export function useServiceTests() {
  const client = useQueryClient();
  const { data } = useQuery<Tests>({ queryKey: serviceTestsKey, queryFn: skipToken, initialData: {} });
  const run = async (key: string, check: Check) => {
    if (!check.test || client.getQueryData<Tests>(serviceTestsKey)?.[key]?.running) return;
    client.setQueryData<Tests>(serviceTestsKey, tests => ({ ...tests, [key]: { running: true } }));
    const attempt = client.getQueryData<Tests>(serviceTestsKey)?.[key];
    let result: FlowTestAttempt;
    try { result = await check.test(); }
    catch (error) { result = { ok: false, detail: (error as Error).message }; }
    // A model probe also verifies matching Automatic intake roles in Core.
    if (check.connection) void client.invalidateQueries({ queryKey: ["quick-intake"] });
    // Settings may have changed while the request was in flight.
    client.setQueryData<Tests>(serviceTestsKey, tests => tests && tests[key] === attempt
      ? { ...tests, [key]: { running: false, result } } : tests);
  };
  return { tests: data ?? {}, run };
}
