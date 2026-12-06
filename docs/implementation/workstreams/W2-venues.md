# W2 · Venue identity, geocoding and spatial catalog

**Objective.** Maintain canonical, routable sports venues and publish read-only spatial/catalog queries to discovery and optimization. Test geocoding in M0 alongside the W1 source spike. The real catalog requires W1 events and acceptable W2 location reconciliation.

**Write ownership.** `backend/{venues,catalog}/**`, `tests/{venues,catalog}/**` and migration drafts for `venues`, venue identity mappings, aliases, parking, venue spatial indexes and W2-owned query views. W1 owns event writes and revisions. W2 submits event read-index changes to W0 with W1 review if ownership crosses tables.

| Task | Prerequisite | Deliverable and local verification |
| --- | --- | --- |
| W2.1 Verify point sources | Provider schemas and independently sourced venue references | Sample provider-ID matches, point/address availability, verified IANA zones and distinct-campus/neutral venues. Document actual coverage and source permissions. |
| W2.2 Resolve venue identity | v1 observations and venue fixtures | Resolver, alias/crosswalk table, point revision and manual review workflow with evidence. Test renames, same-campus venues, changed coordinates and missing/null values. |
| W2.3 Publish catalog reads | W2.2, W1 synthetic then real event publication | `search`, `getEvents`, candidate snapshot and one batched PostGIS viewport query. Test date-only filter semantics, canonical event grouping, team match, cursor stability, index use, origin-independent lookup of off-screen required refs. |
| W2.4 Enrich parking | W2.2 and approved source list, M5 | Structured parking records from authorized venue, campus and municipal sources. Check free/conditional/credential/paid/unknown, effective dates, shuttle notes and revision/verification URLs. |

**Contracts.** Publish `resolveVenue`, `CatalogReader` and `CatalogChange` from the [shared contracts](../shared-contracts.md). WGS84 coordinates, optional street address, IANA zone, provenance and `coordinateVersion` travel together. Separate pin location from verified navigable entrance where the chosen dataset supplies one. Coordinate corrections emit an outbox change and invalidate travel through the cache key. Geocoding ambiguity stays in an operator review queue. Optimize viewport queries by grouped records and PostGIS GiST. Return a documented count/limit and freshness so W3 can render partial results honestly.

**Acceptance and handoff.** Prove an officially named/renamed arena resolves to one ID while distinct sites remain distinct. Prove unresolved games can be listed with no map marker and cannot be returned as routable candidates. Send W1 the venue resolution adapter, W3 the spatial/query contract and source stamps, W4/W8 point versions, and W0 the reconciliation report. Per-assignment parking cost overrides flow through W7 independently of venue metadata.

**Spatial integration.** Deliver the venue resolver independently before W1 canonical publication, then publish catalog reads. Resolve arbitrary origins to IANA zones. Give W3 separate unpaged matching-event and matching-venue counts and stable origin-distance ordering. Version the display point and routable entrance independently. If no verified entrance exists, route from the verified display point only after W4 snap checks. A rename keeps identity. An entrance-only correction invalidates road keys and saved checks.

**Catalog extent.** Accept venues in all countries represented by published schedules. Preserve country, local naming/address and IANA zone when known. Distinguish unresolved point from resolved outside OSRM. Publish global catalog/dropout counts independently of all road queries.

**Summary-only discovery (M1).** Project W1’s access status, denominator, verification time and available counts through `CatalogReader`. Keep missing counts and unavailable ID lists null and preserve the reference scope. A viewport count or an empty road result cannot establish an empty competition slate. Give W3 both the summary-only and independently verified empty fixtures. See the [workflow contracts](../shared-contracts.md#workflow-contracts).
