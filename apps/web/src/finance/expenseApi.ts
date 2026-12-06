import type { ExpenseEstimatePorts } from "./ExpenseEstimateEditor";
import type { CostBasis, ExpenseTarget, ForecastRevision } from "./models";

interface ExpenseRecord {
  version: number;
  value: (Omit<ForecastRevision, "version"> & { basis: CostBasis })[];
}

function currentForecast(record: ExpenseRecord): ForecastRevision {
  const forecast = record.value.find((entry) => entry.basis === "forecast");
  const scope = forecast ?? record.value[0];
  return { version: record.version, amountCents: forecast?.amountCents ?? null,
    reimbursed: forecast?.reimbursed ?? false, label: scope?.label, legId: scope?.legId };
}

export function createExpenseEstimatePorts(apiBase: string, onSaved: ExpenseEstimatePorts["onSaved"],
                                            request: typeof fetch = fetch): ExpenseEstimatePorts {
  const endpoint = (target: ExpenseTarget) => `${apiBase.replace(/\/$/, "")}/finance/expenses/${encodeURIComponent(target.expenseId)}`;
  return {
    async load(target, signal) {
      const response = await request(endpoint(target), { signal, cache: "no-store", credentials: "same-origin" });
      if (response.status === 404) return { version: 0, amountCents: null, reimbursed: false };
      if (!response.ok) throw new Error("Could not load the expense estimate.");
      return currentForecast(await response.json() as ExpenseRecord);
    },
    async save(target, change) {
      const response = await request(endpoint(target), { method: "PUT", cache: "no-store", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(change) });
      if (response.status === 409) throw new Error("This expense has changed. Reload the estimate before saving.");
      if (!response.ok) throw new Error("Could not save the expense estimate.");
      return currentForecast(await response.json() as ExpenseRecord);
    },
    onSaved,
  };
}
