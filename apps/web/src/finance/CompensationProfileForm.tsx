import { useState } from "react";
import type { FormEvent } from "react";
import { centsFromDollars, dollarsFromCents } from "./expenseEstimate";
import type { AssignmentStatus, ProfileTerms, TravelKind, WorkKind, WorkTerms } from "./models";

const workKinds: Record<WorkKind, string> = { setup: "Setup", game: "Game", teardown: "Teardown", overrun: "Overrun" };
const travelKinds: Record<TravelKind, string> = {
  drive: "Baseline driving", transit: "Other transit", buffer: "Contingency", break: "Breaks", wait: "Waiting", rest: "Rest",
};
const assignmentStatuses: Record<AssignmentStatus, string> = {
  unassessed: "Unassessed", available: "Available", requested: "Requested", confirmed: "Confirmed",
  unavailable: "Unavailable", completed: "Completed",
};
const decimalPattern = "[0-9]{1,9}(\\.[0-9]{1,12})?";

export function AssignmentStatusSelect({ value, onChange, disabled }: {
  value: AssignmentStatus; onChange: (status: AssignmentStatus) => void; disabled?: boolean;
}) {
  return <label>
    My assignment
    <select value={value} disabled={disabled} onChange={(event) => onChange(event.target.value as AssignmentStatus)}>
      {Object.entries(assignmentStatuses).map(([status, label]) => <option key={status} value={status}>{label}</option>)}
    </select>
  </label>;
}

function Eligibility<K extends string>({ label, kinds, selected, onChange }: {
  label: string; kinds: Record<K, string>; selected: readonly K[]; onChange: (kinds: K[]) => void;
}) {
  return <fieldset><legend>{label}</legend>
    {(Object.keys(kinds) as K[]).map((kind) => (
      <label key={kind}>
        <input type="checkbox" checked={selected.includes(kind)} onChange={(event) => onChange(event.target.checked
          ? [...selected, kind] : selected.filter((item) => item !== kind))} />
        {kinds[kind]}
      </label>
    ))}
  </fieldset>;
}

function WorkTermsFields({ initial }: { initial: WorkTerms }) {
  const [mode, setMode] = useState(initial.fixedFeeCents === null ? "hourly" : "fixed");
  const [eligible, setEligible] = useState(initial.eligible);
  return <fieldset>
    <legend>Work pay</legend>
    <label>Pay method <select name="workMode" value={mode} onChange={(event) => setMode(event.target.value)}>
      <option value="hourly">Hourly rate</option><option value="fixed">Fixed fee</option>
    </select></label>
    {mode === "hourly" ? <>
      <label>Work rate (USD/hour) <input name="workRate" inputMode="decimal" pattern={decimalPattern}
        defaultValue={initial.hourlyUsd ?? ""} /></label>
      <label>Minimum billable time (seconds) <input name="minimumSeconds" type="number" min={0} step={1}
        required defaultValue={initial.minimumBillableSeconds} /></label>
    </> : <label>Fixed fee (USD) <input name="fixedFee" inputMode="decimal" required
      defaultValue={dollarsFromCents(initial.fixedFeeCents)} /></label>}
    <Eligibility label="Billable work" kinds={workKinds} selected={eligible} onChange={setEligible} />
    {eligible.map((kind) => <input key={kind} name="workEligible" type="hidden" value={kind} />)}
  </fieldset>;
}

function workTerms(form: FormData): WorkTerms {
  const fixed = form.get("workMode") === "fixed";
  const fixedFeeCents = fixed ? centsFromDollars(String(form.get("fixedFee") ?? "")) : null;
  if (fixed && fixedFeeCents === null) throw new Error("Enter a fixed fee.");
  const minimumBillableSeconds = fixed ? 0 : Number(form.get("minimumSeconds"));
  if (!Number.isSafeInteger(minimumBillableSeconds) || minimumBillableSeconds < 0) {
    throw new Error("Enter a whole number of seconds.");
  }
  return { hourlyUsd: fixed ? null : String(form.get("workRate") ?? "") || null, fixedFeeCents,
    minimumBillableSeconds, eligible: form.getAll("workEligible") as WorkKind[] };
}

export function AssignmentPayForm({ initial, save }: { initial: WorkTerms; save: (terms: WorkTerms) => Promise<void> }) {
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const data = new FormData(event.currentTarget);
    setPending(true);
    setMessage("");
    try {
      await save(workTerms(data));
      setMessage("Assignment pay saved.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save assignment pay.");
    } finally {
      setPending(false);
    }
  }
  return <form onSubmit={submit}>
    <fieldset disabled={pending}>
      <WorkTermsFields initial={initial} />
      <button type="submit">{pending ? "Saving…" : "Save assignment pay"}</button>
    </fieldset>
    {message && <p role="status">{message}</p>}
  </form>;
}

export function CompensationProfileForm({ initial, version, save }: {
  initial: ProfileTerms; version: number; save: (expectedVersion: number, terms: ProfileTerms) => Promise<void>;
}) {
  const [paidTravel, setPaidTravel] = useState(initial.paidTravel);
  const [extraCommitted, setExtraCommitted] = useState(initial.extraCommitted);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = new FormData(event.currentTarget);
    setPending(true);
    setMessage("");
    try {
      await save(version, {
        work: workTerms(form), travelHourlyUsd: String(form.get("travelRate")),
        mileageUsdPerMile: String(form.get("mileageRate")), vehicleUsdPerMile: String(form.get("vehicleRate")),
        perDiemCents: centsFromDollars(String(form.get("perDiem"))) ?? 0,
        paidTravel, extraCommitted, flagMissingWorkPay: form.has("flagMissingWorkPay"),
      });
      setMessage("Compensation profile saved.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save the profile.");
    } finally {
      setPending(false);
    }
  }

  return <form onSubmit={submit}>
    <fieldset disabled={pending}>
      <legend>Compensation profile</legend>
      <WorkTermsFields key={version} initial={initial.work} />
      <label>Travel pay (USD/hour) <input name="travelRate" inputMode="decimal" pattern={decimalPattern}
        required defaultValue={initial.travelHourlyUsd} /></label>
      <label>Mileage reimbursement (USD/mile) <input name="mileageRate" inputMode="decimal" pattern={decimalPattern}
        required defaultValue={initial.mileageUsdPerMile} /></label>
      <label>Vehicle operating cost (USD/mile) <input name="vehicleRate" inputMode="decimal" pattern={decimalPattern}
        required defaultValue={initial.vehicleUsdPerMile} /></label>
      <label>Per diem (USD) <input name="perDiem" inputMode="decimal" defaultValue={dollarsFromCents(initial.perDiemCents)} /></label>
      <Eligibility label="Billable travel" kinds={travelKinds} selected={paidTravel} onChange={setPaidTravel} />
      <Eligibility label="Additional committed time" kinds={travelKinds} selected={extraCommitted}
        onChange={setExtraCommitted} />
      <label><input type="checkbox" name="flagMissingWorkPay" defaultChecked={initial.flagMissingWorkPay} />
        Flag missing work rates</label>
      <button type="submit">{pending ? "Saving…" : "Save profile"}</button>
    </fieldset>
    {message && <p role="status">{message}</p>}
  </form>;
}
