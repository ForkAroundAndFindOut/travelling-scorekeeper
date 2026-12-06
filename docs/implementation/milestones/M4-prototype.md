# M4 · Private prototype acceptance

**Release outcome.** A private pilot completes the core workflow on real schedules with a reproducible release record. W0 holds the gate and independently verifies delivery from W1–W8.

**Start and dependency.** W6 can implement export formatting once the timeline and finance contracts are available. W0 can create automated checks on fixtures and run parts in parallel. Exit needs M3, W6 exports and revision handling, live run evidence, and production-like release checks. Test an upgraded DB and a fresh installation.

**Scope and contracts.** Validate read and write access and retries for private saved items; ensure exports represent the intended draft version, eligibility and freshness. Run site browser and API tests using one pinned OSRM network, catalog snapshot, and compensation/validator/objective versions. Keep data observations and benchmarking details reproducible within provider rights.

| ID | Prototype user check | Responsible evidence |
| --- | --- | --- |
| P1 | Import a real NCAA football and basketball schedule. | W1 authorized import and reconciliation, M1 |
| P2 | Resolve venue locations into a canonical database. | W2 canonical points, aliases and manual-review fixtures, M1 |
| P3 | Display venues and events on an interactive map. | W3 browser and catalog checks, M1 |
| P4 | Filter by date range, sport, league and team. | W3 browser assertions for each dimension, M1 |
| P5 | Select an origin and freely explore geographic regions. | W3 panning, stale results and out-of-coverage checks, M1 |
| P6 | Bookmark venues and individual events. | W3 reload/reopen, M1 |
| P7 | Select required, preferred and excluded events. | W6 selection and W8 enforcement, M2/M3 |
| P8 | Calculate road time and distance using OSRM. | W4 real results and directional warm/cold evidence, M2 |
| P9 | Construct and validate a manual itinerary. | W5/W6 edit and feasibility regression, M2 |
| P10 | Generate at least three distinct suggested itineraries. | W8 three real-data alternatives in the joined playtest plus independent synthetic oracle, M3/M4 |
| P11 | Support unrestricted or user-selected final events. | W5/W8 terminal and open tests, M2/M3 |
| P12 | Calculate billable time, mileage, expenses and net earnings. | W7 golden case, W6/W8 parity, M3 |
| P13 | Save, modify and export an itinerary. | W6 private saved-draft E2E, CSV/ICS/printable HTML, M4 |

**Reliability and performance gate.** Simulate provider outage, partial/capped import, cancellation, venue relocation and start confirmation. Recheck saved affected drafts, stale banners, explicit errors and retained required refs. Separately test the planned golf parent/session contract with synthetic data even though live golf is an expansion lane. Verify backup/restore, job retries, credential isolation, old edits, bad or stale routes, and private exports. Measure agreed representative workloads and record hardware, cache condition, event/venue counts, p50/p95, database/road versions and zero paid routing usage. The design targets are map/filter under 500 ms, warm road lookup under 100 ms, manual validation under one second, regional warm search in 1–3 seconds, and larger multi-region search under 15 seconds where practical. Record misses and make consequences explicit in the gate decision. Run the single real-data playtest below as well as the independent synthetic oracle and failure cases.

**Handoff.** Publish test result and exact commands or observed flow, all 13 pass/fail results, performance measurements, source rights and coverage notes, version pins and deployment/restore steps. Private pilot approval requires an evidenced result for each item. Expanded-league readiness is adjudicated separately.

## Joined acceptance run

W0 pins one authorized football/basketball cohort, its evidence-as-of clock, a connected OSRM graph and all policies. Select a trip window with three genuinely different feasible routes under the documented geography rule. Record cohort-wide ready counts and check each planned stop against independent reference facts. An authorized historical snapshot can prove the repeatable workflow only if schedule facts reflect what was known at the planning clock. Record live-forward readiness separately; current live use requires a verified upcoming slate and change coverage. If the real cohort cannot produce three routes, record the failed/conditional gate and widen the measured region/window or source coverage before retrying.

1. Import both real schedules and demonstrate canonical venues, map and independent filters (P1–P4). Set exact availability and origin, pan away, save a venue and an event (P5–P6).
2. Mark required/preferred/excluded refs, create a manual draft, show directed OSRM legs and validate it (P7–P9).
3. Generate three distinct road itineraries in the UI, compare open-ended results and a branch with a selected final, and adopt one (P10–P11). Compare projected amounts with the full ledger, edit an expense and revalidate (P12).
4. Save, reopen through My routes from a new session, then export that revision to CSV, ICS and printable HTML (P13). Link the assertions, job/result IDs, draft revisions, route signatures, screenshots and export versions in one run record. Verify cancellation/relocation recovery separately against a changed copy of the snapshot.

The review checks documentation traceability. Executing this playtest and measuring performance belong to the future build.

**Coverage evidence attached to P1–P5 and P8–P10.** Attach the unfiltered competition/season catalog reconciliation, then identify the geographic/time subset used for the itinerary run. Pan to a located fixture outside OSRM, verify it remains in discovery with its venue and schedule details, and request an estimate that returns `out_of_coverage`. P8–P10 use the supported road region. The 13-check prototype result does not certify other competitions’ schedule completeness.

**Revision, format and layout checks (P3/P10/P12/P13).** Select a retained revision, then save a newer draft in another session. Export the selected revision and reconcile its CSV and printable HTML line items and totals with its ledger. Check default calendar entries use timed work windows, venue and snapshot status. Change the selected revision’s derived assessment after opening the chooser and expect a conflict and refreshed choice before download. Exercise discovery, comparison and editing at desktop and phone widths and at 200% zoom, checking focus, control order and reachability. See the [workflow contracts](../shared-contracts.md#workflow-contracts).
