import { useId, useState } from "react";
import { ExpenseEstimateEditor } from "./ExpenseEstimateEditor";
import type { ExpenseEstimatePorts } from "./ExpenseEstimateEditor";
import { displayUsd, editableTarget } from "./expenseEstimate";
import type { AssignmentRef, ExpenseTarget, Ledger } from "./models";

const headings = { known: "Trip finances", estimated: "Projected finances", incomplete: "Incomplete costs" };
const assumptionLabels: Record<string, string> = {
  unconfirmed_work_projected: "Earnings for unconfirmed work are projected.",
  work_pay_unconfigured: "One or more assignments need a pay rate.",
  forecast_expenses_used: "Totals include forecast expenses.",
  actual_expenses_replace_forecasts: "Actual expenses replace the corresponding forecasts.",
};
const reasonLabels: Record<string, string> = {
  parking_unknown: "Parking cost is unknown.",
  road_distance_unknown: "The road distance is unavailable.",
  estimate_cleared: "An expense estimate is needed.",
};

function elapsed(seconds: number) {
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remaining = seconds % 60;
  return [hours && `${hours}h`, minutes && `${minutes}m`, remaining && `${remaining}s`].filter(Boolean).join(" ") || "0m";
}

function assignmentName(ref: AssignmentRef): string {
  return ref.sessionId ? `${ref.eventId} · ${ref.sessionId}` : ref.eventId;
}

interface FinancePanelProps {
  ledger: Ledger;
  validationStatus: "feasible" | "infeasible" | "indeterminate";
  expenseEstimates?: ExpenseEstimatePorts;
  assignmentLabel?: (ref: AssignmentRef) => string;
}

export function FinancePanel({ ledger, validationStatus, expenseEstimates,
                                assignmentLabel = assignmentName }: FinancePanelProps) {
  const heading = useId();
  const editorId = useId();
  const [target, setTarget] = useState<ExpenseTarget | null>(null);
  const known = ledger.status === "incomplete" ? "Known " : "";
  const costs = ledger.operatingCostCents + ledger.knownExpenseCents;

  return (
    <section aria-labelledby={heading}>
      <h3 id={heading}>{headings[ledger.status]}</h3>
      {validationStatus === "infeasible" && <p role="status"><strong>Itinerary infeasible</strong></p>}
      {validationStatus === "indeterminate" && <p role="status"><strong>Feasibility unresolved</strong></p>}
      <dl>
        <dt>{known}gross</dt><dd>{displayUsd(ledger.grossCents)}</dd>
        <dt>{known}costs</dt><dd>{displayUsd(costs)}</dd>
        <dt>Net</dt><dd>{displayUsd(ledger.netCents)}</dd>
        <dt>Billable time</dt><dd>{elapsed(ledger.billableSeconds)}</dd>
        <dt>Committed time</dt><dd>{elapsed(ledger.committedSeconds)}</dd>
        <dt>Net per committed hour</dt><dd>{displayUsd(ledger.netPerCommittedHourCents)}</dd>
      </dl>
      {ledger.missingLines.length > 0 && (
        <ul>
          {ledger.missingLines.map((line) => {
            const editable = editableTarget(line);
            const name = line.ref ? assignmentLabel(line.ref) : null;
            return <li key={line.expenseLineId}>
              {name && <strong>{name} · </strong>}{reasonLabels[line.reason] ?? line.reason}{" "}
              {editable && expenseEstimates && (
                <button type="button" aria-label={`Add estimate for ${editable.expenseKind} at ${name}`}
                  aria-expanded={target?.lineId === editable.lineId} aria-controls={editorId}
                  onClick={() => setTarget(target?.lineId === editable.lineId ? null : editable)}>
                  Add estimate
                </button>
              )}
            </li>;
          })}
        </ul>
      )}
      {expenseEstimates && <div id={editorId}>
        {target && <ExpenseEstimateEditor key={target.lineId} target={target} ports={expenseEstimates}
          assignmentLabel={assignmentLabel(target.assignmentRef)} />}
      </div>}
      {ledger.assumptions.length > 0 && <ul>{ledger.assumptions.map((assumption) => (
        <li key={assumption}>{assumptionLabels[assumption] ?? assumption}</li>
      ))}</ul>}
      <details>
        <summary>Itemized finances</summary>
        <ul>{ledger.lines.map((line) => (
          <li key={line.id}>
            {line.ref && `${assignmentLabel(line.ref)} · `}{line.label} · {displayUsd(line.amountCents)} · {line.valuation}
          </li>
        ))}</ul>
      </details>
    </section>
  );
}
