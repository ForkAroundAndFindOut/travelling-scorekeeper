// Synthetic static rendering against a compiled finance entry point.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { test } from "node:test";

const entry = process.env.W7_FINANCE_WEB_ENTRY;

function render() {
  const load = createRequire(resolve(entry));
  const React = load("react");
  const { renderToStaticMarkup } = load("react-dom/server");
  const components = load(resolve(entry));
  return { ...components, renderComponent: (Component, props) => renderToStaticMarkup(React.createElement(Component, props)) };
}

test("shared incomplete fixture exposes known subtotals and the named edit", { skip: !entry }, () => {
  const { FinancePanel, renderComponent } = render();
  const pack = JSON.parse(readFileSync(new URL("../../contracts/v1/fixtures.json", import.meta.url), "utf8"));
  const ledger = pack.cases.find((example) => example.name === "incomplete-ledger").data;
  const html = renderComponent(FinancePanel, {
    ledger, validationStatus: "infeasible", assignmentLabel: () => "Synthetic west game",
    expenseEstimates: { load: async () => {}, save: async () => {}, onSaved: () => {} },
  });
  for (const label of ["Incomplete costs", "Itinerary infeasible", "Known gross", "Known costs", "Unknown",
    "Add estimate for parking at Synthetic west game"]) assert.ok(html.includes(label), label);
});

test("profile form exposes pay and independent travel controls", { skip: !entry }, () => {
  const { CompensationProfileForm, renderComponent } = render();
  const html = renderComponent(CompensationProfileForm, {
    initial: { work: { hourlyUsd: "60", fixedFeeCents: null, minimumBillableSeconds: 0,
      eligible: ["setup", "game", "teardown"] }, travelHourlyUsd: "25", mileageUsdPerMile: "0.55",
      vehicleUsdPerMile: "0.30", perDiemCents: 0, paidTravel: ["drive"], extraCommitted: [], flagMissingWorkPay: true },
    version: 1, save: async () => {},
  });
  for (const label of ["Compensation profile", "Work rate", "Baseline driving", "Mileage reimbursement",
    "Save profile"]) assert.ok(html.includes(label), label);
});
