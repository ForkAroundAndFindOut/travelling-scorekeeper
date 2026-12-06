import type { AssignmentRef } from "../../../../contracts/v1/types";
export type { AssignmentRef, Ledger, MissingLine, MoneyLine } from "../../../../contracts/v1/types";
export type AssignmentStatus = "unassessed" | "available" | "requested" | "confirmed" | "unavailable" | "completed";
export type CostBasis = "forecast" | "actual";
export type ExpenseKind = "parking" | "toll" | "fare" | "vehicle_operating" | "custom";
export type WorkKind = "setup" | "game" | "teardown" | "overrun";
export type TravelKind = "drive" | "transit" | "buffer" | "break" | "wait" | "rest";

export interface WorkTerms {
  hourlyUsd: string | null;
  fixedFeeCents: number | null;
  minimumBillableSeconds: number;
  eligible: readonly WorkKind[];
}

export interface ProfileTerms {
  work: WorkTerms;
  travelHourlyUsd: string;
  mileageUsdPerMile: string;
  vehicleUsdPerMile: string;
  perDiemCents: number;
  paidTravel: readonly TravelKind[];
  extraCommitted: readonly TravelKind[];
  flagMissingWorkPay: boolean;
}

export interface ExpenseTarget {
  lineId: string;
  expenseId: string;
  expenseKind: ExpenseKind;
  assignmentRef: AssignmentRef;
  legId?: string | null;
  reason: string;
}

export interface ForecastRevision {
  version: number;
  amountCents: number | null;
  reimbursed: boolean;
  label?: string | null;
  legId?: string | null;
}

export interface ExpenseWrite {
  basis: "forecast";
  expectedVersion: number;
  terms: {
    kind: ExpenseKind;
    assignmentRef: AssignmentRef;
    legId?: string | null;
    amountCents: number | null;
    reimbursed: boolean;
    reason?: string;
    label?: string;
  };
}
