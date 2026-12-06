# M5 · Additional coverage and reliability

**Release outcome.** Add competitions and data quality features independently, with coverage measured and enabled per competition and season. W0 signs off with W1 acquisition, W2 venues, and affected W3/W5–W8 owners.

**Start and dependency.** Market/rights research and fixture design can begin in M0. Build adapter and parking tasks after the relevant contracts are stable. Production enablement follows M4 and each independent feed's rights and data gate. Golf sessions additionally require end-to-end support in canonical data, venue assignment, editor, feasibility, optimizer, finance and export.

| Parallel track | Owner / contract | Deliverable and acceptance evidence |
| --- | --- | --- |
| Additional schedules | W1 producer and W2 venue/catalog reader | Close remaining P0 gaps, then validate P1 FCS and PGA Tour/designated majors, P2 FIFA World Cup, UEFA Champions League, UEFA European Championship and Copa América, then P3 D-I women’s basketball and WNBA. Keep Future TGL pending source validation. For each competition validate all published phases and venues across markets using the [source register](../source-register.md). |
| Golf sessions | W1 parent/session identities, W2 courses, W5–W8 selectable assignments | Model PGA/designated majors as parent(s) with individual round/shift choices. Prove independent sessions, a multi-course case, postponed-round update and no mandatory full-tournament commitment. Price and export the selected sessions individually. |
| Venue parking | W2 metadata, W3 display, W7 cost overrides | Add official sources and effective-date restrictions for free, conditional, credential-only, paid and unknown. Verify per-event cost overrides leave venue facts intact and expose last verification. |
| Operations and network extent | W0 runtime, W1/W2 data health, W4 maps/roads, W8 search benchmarking | Source health thresholds and recovery evidence, routing coverage growth with version rollovers and cache tests, bounded multi-region search and optional separately approved traffic verification. Re-run data retention and published rights checks on each added provider. |

**Integration and release handoff.** Each track hands W0 its contract compatibility test, independently enabled config, source license/coverage file, test results and rollback path. Gate the catalog by competition/season and gate OSRM network expansion separately. Newly added fixtures must leave the M4 prototype successful, and a feed disabled after an outage should leave last-good snapshots available with freshness status where allowed. Forecast costs from measured volumes and provider quotes before expanding coverage. Automated travel reservation/search, accommodation and comprehensive soccer remain outside this milestone.

**Session and priority boundary.** Freeze session references at M0, round-trip synthetic golf sessions at M4 and verify live tournaments against the P1 organizer calendars. Each additional competition receives an independent coverage report, including unpublished, incomplete and stale states. A rights or coverage gap does not remove it from scope.
