import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { dollarsFromCents, forecastChange } from "./expenseEstimate";
import type { ExpenseTarget, ExpenseWrite, ForecastRevision } from "./models";

export interface ExpenseEstimatePorts {
  load: (target: ExpenseTarget, signal: AbortSignal) => Promise<ForecastRevision>;
  save: (target: ExpenseTarget, change: ExpenseWrite) => Promise<ForecastRevision>;
  onSaved: (target: ExpenseTarget) => void | Promise<void>;
}

const expenseLabels = { parking: "Parking", toll: "Toll", fare: "Fare", vehicle_operating: "Vehicle cost", custom: "Expense" };

export function ExpenseEstimateEditor({ target, ports, assignmentLabel }: {
  target: ExpenseTarget; ports: ExpenseEstimatePorts; assignmentLabel?: string;
}) {
  const headingId = useId();
  const [current, setCurrent] = useState<ForecastRevision | null>(null);
  const [dollars, setDollars] = useState("");
  const [reimbursed, setReimbursed] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [reload, setReload] = useState(0);
  const { load, save, onSaved } = ports;
  const { assignmentRef, expenseId, expenseKind, legId, lineId, reason } = target;
  const { eventId, sessionId } = assignmentRef;

  useEffect(() => {
    const controller = new AbortController();
    setCurrent(null);
    setError("");
    setStatus("");
    const lookup = { assignmentRef: { eventId, sessionId }, expenseId, expenseKind, legId, lineId, reason };
    load(lookup, controller.signal).then((forecast) => {
      if (controller.signal.aborted) return;
      setCurrent(forecast);
      setDollars(dollarsFromCents(forecast.amountCents));
      setReimbursed(forecast.reimbursed);
    }).catch(() => {
      if (!controller.signal.aborted) setError("Could not load the expense estimate.");
    });
    return () => controller.abort();
  }, [load, eventId, sessionId, expenseId, expenseKind, legId, lineId, reason, reload]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (current === null || pending) return;
    setPending(true);
    setError("");
    setStatus("");
    try {
      let saved;
      try {
        saved = await save(target, forecastChange(target, current, dollars, reimbursed));
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : "Could not save the estimate.");
        return;
      }
      setCurrent(saved);
      setDollars(dollarsFromCents(saved.amountCents));
      setReimbursed(saved.reimbursed);
      try {
        await onSaved(target);
        setStatus(saved.amountCents === null ? "Estimate cleared." : "Estimate saved.");
      } catch {
        setStatus("Estimate saved. Refresh the route to see the updated finances.");
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <form aria-labelledby={headingId} onSubmit={submit}>
      <h4 id={headingId}>{expenseLabels[expenseKind]} forecast · {assignmentLabel ?? eventId}</h4>
      {current === null ? !error && <p role="status">Loading estimate…</p> : (
        <fieldset disabled={pending}>
          <label>
            Amount in USD
            <input inputMode="decimal" value={dollars} onChange={(event) => setDollars(event.target.value)} />
          </label>
          <p>Leave the amount blank to clear the estimate.</p>
          <label>
            <input type="checkbox" checked={reimbursed} onChange={(event) => setReimbursed(event.target.checked)} />
            Reimbursed
          </label>
          <button type="submit">{pending ? "Saving…" : "Save estimate"}</button>
        </fieldset>
      )}
      {status && <p role="status">{status}</p>}
      {error && <p role="alert">{error}</p>}
      {error && <button type="button" onClick={() => setReload((count) => count + 1)}>Reload estimate</button>}
    </form>
  );
}
