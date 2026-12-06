import type { ExpenseKind, ExpenseTarget, ExpenseWrite, ForecastRevision, MissingLine } from "./models";

const editableKinds: ReadonlySet<string> = new Set(["parking", "toll", "fare", "vehicle_operating", "custom"]);

export function editableTarget(line: MissingLine): ExpenseTarget | null {
  if (!line.ref || !editableKinds.has(line.kind)) return null;
  const prefix = "expense:";
  const expenseId = line.expenseLineId.startsWith(prefix) ? line.expenseLineId.slice(prefix.length) : line.expenseLineId;
  if (!expenseId) return null;
  return { lineId: line.expenseLineId, expenseId, expenseKind: line.kind as ExpenseKind,
    assignmentRef: line.ref, reason: line.reason };
}

export function centsFromDollars(value: string): number | null {
  const trimmed = value.trim();
  if (trimmed === "") return null;
  if (!/^\d+(\.\d{1,2})?$/.test(trimmed)) throw new Error("Enter a dollar amount with up to two decimal places.");
  const [dollars, fraction = ""] = trimmed.split(".");
  const cents = BigInt(dollars) * 100n + BigInt(fraction.padEnd(2, "0"));
  if (cents > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error("Enter a smaller amount.");
  return Number(cents);
}

export function dollarsFromCents(value: number | null): string {
  if (value === null) return "";
  const cents = BigInt(Math.abs(value));
  return `${value < 0 ? "-" : ""}${cents / 100n}.${String(cents % 100n).padStart(2, "0")}`;
}

const integerFormat = new Intl.NumberFormat("en-US");

export function displayUsd(value: number | null): string {
  if (value === null) return "Unknown";
  const cents = BigInt(Math.abs(value));
  return `${value < 0 ? "-" : ""}$${integerFormat.format(cents / 100n)}.${String(cents % 100n).padStart(2, "0")}`;
}

export function forecastChange(target: ExpenseTarget, current: ForecastRevision,
                               dollars: string, reimbursed: boolean): ExpenseWrite {
  const amountCents = centsFromDollars(dollars);
  return {
    expectedVersion: current.version,
    basis: "forecast",
    terms: {
      kind: target.expenseKind,
      assignmentRef: target.assignmentRef,
      legId: target.legId ?? current.legId,
      amountCents,
      reimbursed,
      ...(amountCents === null ? { reason: target.reason } : {}),
      ...(current.label ? { label: current.label } : {}),
    },
  };
}
