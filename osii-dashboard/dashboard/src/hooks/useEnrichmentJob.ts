// src/hooks/useEnrichmentJob.ts
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { runEnrichmentJob } from "../api/jobs";
import type { ScopeDescribeRequest } from "../api/types";

export function useEnrichmentJob() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: {
      enricher_name: string;
      input_product?: import("../api/tools").ProductSelection;
      scope: ScopeDescribeRequest;
      model_bindings?: Record<string, string>;
      enricher_config?: Record<string, unknown>;
    }) => runEnrichmentJob(payload),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["processing-runs"] }),
        queryClient.invalidateQueries({ queryKey: ["enrichments"] }),
        queryClient.invalidateQueries({ queryKey: ["objects"] }),
        queryClient.invalidateQueries({ queryKey: ["scopes", "summaries"] }),
      ]);
    },
  });
}