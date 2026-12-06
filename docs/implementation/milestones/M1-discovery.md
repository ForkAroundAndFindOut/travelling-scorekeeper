# M1 · Real schedules on an interactive map

**Release outcome.** A user can see real NCAA FBS and men's basketball fixtures at canonical venues, filter them, and move around the map with a fixed origin and saved pins. W0 signs off with W1 schedules, W2 spatial catalog and W3 discovery.

**Start and dependency.** W1 can build import plumbing and W2/W3 can build against synthetic records at v1. For this checkpoint require M0 approved rights/coverage and fixture baseline, real W1 publication, then W2 catalog reads, then W3 browser integration. W4–W8 local work may continue in parallel.

**Scope and contracts.** Private server-side ingestion writes `SportsEvent` and references canonical `Venue`. `CatalogReader.search` and HTTP discovery endpoints carry freshness, time confidence, bounds and grouping. Events missing coordinates can appear in lists. Viewport updates use catalog reads. The origin can be a saved point, city/address, device location or map pin. Panning updates the displayed results. Pins are stored independently of assignment selections. See [contracts](../shared-contracts.md).

**Acceptance evidence.**

- Run the W1 CLI over the full configured range of each enabled P0 competition, write the catalog, repeat the run, compare stable IDs, and surface gaps in any of the four. Prove the real NCAA football and basketball imports for P1 of the prototype checklist. Compare with the independent competition/season census and demonstrate partial-fetch preservation.
- Verify one campus with multiple distinct canonical venues and at least one proven event-to-venue match in the browser. An ambiguous point is excluded from map/routing and visible in data health.
- In desktop and mobile layouts filter by date, sport, league and team. Pan away from a saved venue and change origin independently. Save and reopen one venue bookmark and one event bookmark and demonstrate useful empty/no-coverage states.

**Handoff.** W0 records the dataset version, per-competition catalog and venue/confirmed-time reports, browser evidence and separate OSRM coverage. Demonstrate discovery of a published foreign or neutral venue outside the road graph and retention of an unresolved venue in listing results. W6/W8 receive canonical refs and candidate contract. Prototype checks P1–P6 have first functional evidence here.

**Gate additions.** W2 releases resolver first, W1 publishes reconciled events and W2 exposes the populated spatial views to W3. Demonstrate a recurring refresh, operator data-health drilldown, named-origin save/restore, cluster counts independent of pagination, nearest-first sorting and precise origin-zone availability controls.

**Coverage readout (P1–P3).** Open a summary with a verified published denominator and missing breakdowns. Check that discovery displays access status, denominator and **Unknown**. Contrast a verified empty window with an unpublished window and confirm the independent routing readout stays available. See the [workflow contracts](../shared-contracts.md#workflow-contracts).
