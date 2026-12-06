# M2 · Manual road itinerary

**Release outcome.** A user can add selected real assignments to an empty draft, mark a preference and terminal event, validate road travel, and save/reopen the edited timeline. W0 signs off with W4 road routing, W5 feasibility and W6 editor.

**Start and dependency.** W4 develops OSRM and its cache while W5 develops pure time rules, and W6 develops optimistic drafts and editor using a stub. For checkpoint exit require M1 and integrate W4 base estimate → W5 validation → W6 edit flow. W7 pricing and W8 solver fixtures proceed independently.

**Scope and contracts.** `TravelEstimator` returns versioned base seconds/meters and typed failures. W5 applies work windows, buffers, rest, caps, and final-event semantics through `validate`. W6 stores refs and settings, retains bookmarks independently, and saves a revisioned draft. W6 shows actual calculated commitments, slack, drives and rests versus editable assumptions. Support fixed manual travel/time input for other modes and use OSRM for automated driving. [Shared contracts](../shared-contracts.md)

**Acceptance evidence.**

- In real OSRM integration, exercise A→B and B→A, selected leg geometry, same-site zero, unknown or out-of-coverage, and warm load with a versioned key. Ensure the map browsing path generated zero paid routing calls.
- Use an ordered manual itinerary to demonstrate valid connection, insufficient travel gap, overlap, required conflict, terminal constraint, unknown start, cross-time-zone and DST logic, and multi-day rest/drive limits. Prove a route with typed unknown road travel cannot show feasible status.
- Use an empty draft in the browser to add/remove or replace events, edit travel/departure, mark required/preferred/excluded, select a final event and recalculate. Save through a conflict, reload with reasons, resolve the conflict and verify the updated version/timeline.

**Handoff.** Give M3 a known validator/road profile pair and a versioned draft apply surface. Give release QA directional cache, calendar-policy, persistence and browser evidence. Prototype checks P7–P9 and the manual final-event portion of P11 have first functional evidence here.

**Policy and library tests.** Exercise the shared eligibility decision in a draft with a postponed required event. Check an early-morning trip crossing 04:00, an allocation requiring delayed departure, and a locked flight between two road legs with separate endpoints. Open My routes in a new session and select the intended saved version without supplying an ID.

**Driving policy checks.** Verify whole-hour inputs and identical manual/optimizer policy snapshots. At the default, reject 12 hours plus one second of actual driving. At the 16-hour selection, accept an otherwise feasible single-day OSRM fixture starting at 04:00 with 16 hours driving, seven 15-minute breaks and 3 hours 12 minutes contingency (20 hours 57 minutes elapsed). Flag the duty advisory and reserve eight continuous hours before subsequent duty. Reject over 16 hours of driving, fractional settings, insufficient rest or an explicitly configured shorter duty cap.
