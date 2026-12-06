// Synthetic missing parking fixture and versioned correction flow.
import assert from "node:assert/strict";
import { test } from "node:test";
import { centsFromDollars, displayUsd, editableTarget, forecastChange } from "../../apps/web/src/finance/expenseEstimate.ts";
import { createExpenseEstimatePorts } from "../../apps/web/src/finance/expenseApi.ts";

const missingLine = Object.freeze({ expenseLineId: "expense:synthetic:greenville-parking", kind: "parking",
  reason: "parking_unknown", ref: { eventId: "synthetic:greenville", sessionId: "synthetic:round-one" } });

test("forecast edit preserves the line, assignment and expected version", () => {
  const target = editableTarget(missingLine);
  assert.equal(target.lineId, missingLine.expenseLineId);
  assert.equal(target.expenseId, "synthetic:greenville-parking");
  assert.equal(editableTarget({ ...missingLine, ref: null }), null);
  assert.deepEqual(forecastChange(target, { version: 5 }, "10.01", true), {
    expectedVersion: 5, basis: "forecast", terms: { kind: "parking", assignmentRef: missingLine.ref,
      legId: undefined, amountCents: 1001, reimbursed: true },
  });
  assert.equal(forecastChange(target, { version: 5 }, "  ", false).terms.reason, "parking_unknown");
  assert.equal(centsFromDollars("0.00"), 0);
  assert.equal(centsFromDollars("90071992547409.91"), Number.MAX_SAFE_INTEGER);
  for (const invalid of ["1e2", "-5", "10.001", "90071992547409.92"]) {
    assert.throws(() => centsFromDollars(invalid));
  }
  assert.equal(displayUsd(191250), "$1,912.50");
  assert.equal(displayUsd(-3), "-$0.03");
  assert.equal(displayUsd(null), "Unknown");
});

test("expense API loads a forecast and rejects a concurrent change", async () => {
  const target = editableTarget(missingLine);
  const requests = [];
  const mock = async (url, init) => {
    requests.push({ url, init });
    if (init.method === "PUT") return new Response(null, { status: 409 });
    return Response.json({ version: 4, value: [
      { basis: "forecast", amountCents: 2000, reimbursed: false },
      { basis: "actual", amountCents: 1800, reimbursed: false },
    ] });
  };
  const api = createExpenseEstimatePorts("/api/", () => {}, mock);
  const forecast = await api.load(target, new AbortController().signal);
  assert.equal(forecast.amountCents, 2000);
  await assert.rejects(() => api.save(target, forecastChange(target, forecast, "12", false)), /Reload the estimate/);
  assert.equal(requests[0].url, "/api/finance/expenses/synthetic%3Agreenville-parking");
  assert.equal(requests[0].init.cache, "no-store");
  assert.equal(JSON.parse(requests[1].init.body).expectedVersion, 4);
});
