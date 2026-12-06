import { useState } from "react";
import { createRoot } from "react-dom/client";
import { CompareRoutes, createOptimizationClient, type OptimizationResponse, type SubmitRequest } from "../../apps/web/src/optimization";

declare global {
  interface Window {
    syntheticComparison: Record<"normal" | "incomplete" | "corrected" | "partial", OptimizationResponse> & {
      request: SubmitRequest;
    };
    syntheticActions: unknown[];
  }
}

const scenarios = window.syntheticComparison;
window.syntheticActions = [];
const requested = new URLSearchParams(location.search).get("scenario");
const initial = requested === "incomplete" ? scenarios.incomplete :
  requested === "partial" ? scenarios.partial : scenarios.normal;

const client = createOptimizationClient(async (_url, init) => {
  window.syntheticActions.push({ kind: "request", data: JSON.parse(String(init?.body)) });
  return scenarios.corrected;
});

function Harness() {
  const [job, setJob] = useState(initial);
  const [highlight, setHighlight] = useState<string>();
  return (
    <CompareRoutes job={job} selectedResultId={highlight}
      searchSummary="Synthetic weekend · Open destination"
      assignmentLabel={(ref) => ref.eventId}
      onShowOnMap={(overlay) => {
        setHighlight(overlay.resultId);
        window.syntheticActions.push({ kind: "overlay", data: overlay });
      }}
      onViewDetails={(selection) => window.syntheticActions.push({ kind: "details", data: selection })}
      onUseRoute={(selection) => window.syntheticActions.push({ kind: "adoption-preview", data: selection })}
      onAddEstimate={(selection, line) => {
        window.syntheticActions.push({ kind: "estimate", data: { selection, line } });
        void client.afterExpenseSave(scenarios.request, "synthetic-expenses-2", "new-fixture-key").then(setJob);
      }}
      onRetry={() => window.syntheticActions.push({ kind: "retry" })}
      onNarrowSearch={() => window.syntheticActions.push({ kind: "narrow" })}
    />
  );
}

createRoot(document.getElementById("root")!).render(<Harness />);
