# Sports Travel Intelligence Platform implementation plan

Build a map-first planner for a traveling sports professional. The prototype imports real college schedules, finds opportunities around an origin, builds and checks a road itinerary, compares financially distinct routes, and saves and exports the selected plan. A sporting event and a confirmed assignment are separate records.

The [product and UI workflow mockup](workflow-mockup.md) follows a scorekeeper through discovery, manual planning, route comparison, and export. Use it alongside the [shared contracts](shared-contracts.md) when implementing the desktop and mobile screens.

## Scope and architecture

The catalog targets all published fixtures for each competition in the [source register](source-register.md), within a rolling 365-day forward window or an explicit historical range. Collection includes every U.S. market, neutral sites and international venues. W1 onboards sources in P0, P1, P2, P3 order, with TGL pending future validation. Raleigh and the Carolinas–southern Virginia road graph provide a routing/playtest cohort only. The discovery map and event list cover the full imported catalog.

Use React, TypeScript, Vite, MapLibre, TanStack Query, and scoped client state for a responsive PWA. Use FastAPI, SQLAlchemy/Alembic, PostgreSQL/PostGIS, a database-backed background job queue, and Python for ingestion, feasibility, finance and optimization. Run the web app, API, database, worker and regional OSRM via Docker Compose. Keep these as logical module boundaries in a single application repository. Use licensed vector tiles, independently generated road estimates, and deterministic planning and financial calculations. Start with a private, single-user deployment and carry owner identity through saved resources and jobs. Public or multi-user deployment has a separate readiness gate.

Automate personal-vehicle and rental-vehicle road legs. Support manual travel commitments with typed duration and cost, and reserve rest without booking accommodation. Implement the P0 catalog first, then the remaining source priorities. Regional road coverage can expand independently. Automated flight and rail search, accommodations, ticketing, live navigation, player statistics, TGL, and comprehensive soccer remain outside the prototype.

## Master dependency graph

Solid arrows are prerequisites for real integration or release. Dashed arrows are fixture-based start permissions. A label with multiple incoming solid arrows requires all of them. Workstreams may complete their local tasks before the prior milestone exits.

```mermaid
flowchart TD
  K[W0 contract and fixture baseline]
  P[W1 competition source rights and reference inventory]
  CLI[W1 standalone Python CLI and adapter interfaces]
  S[Authorized source batches and competition coverage reports]
  R0[W4 regional OSRM feasibility]
  M0[M0 feasibility and foundations]
  B[W0 DB outbox and leased worker]
  G[W2 venue resolver]
  E[W1 canonical publication]
  D[W2 spatial and candidate reads]
  A[W6 adoption integration and W3 road overlay]
  U[W3 map and discovery]
  R[W4 road estimates and versioned cache]
  V[W5 validator and timeline]
  I[W6 draft storage and adoption port]
  F[W7 finance and profile integration]
  O[W8 candidate search, worker and comparison]
  M1[M1 real schedule and map]
  M2[M2 manual road itinerary]
  M3[M3 optimized and priced alternatives]
  X[W6 exports and revision checks plus W0 release QA]
  M4[M4 prototype acceptance]
  Y[Expanded feeds, golf, parking and reliability]
  M5[M5 coverage expansion]
  K --> M0
  P --> M0
  R0 --> M0
  K --> CLI
  P --> S
  CLI --> S
  S --> E
  K --> B
  B --> G
  G --> E
  E --> D
  B --> I
  B --> O
  K -.-> U
  K -.-> V
  K -.-> I
  K -.-> F
  K -.-> O
  K --> R
  R0 --> R
  D --> U
  U --> M1
  M0 --> M1
  R --> V
  V --> M2
  I --> M2
  M1 --> M2
  D --> O
  V --> O
  F --> O
  R --> O
  O --> A
  I --> A
  U --> A
  R --> A
  A --> M3
  M2 --> M3
  E --> X
  G --> X
  V --> X
  I --> X
  F --> X
  M3 --> M4
  X --> M4
  K --> Y
  M4 --> M5
  Y --> M5
```

## Execution roadmap

| Gate and owner | Concurrent start or continuation | Sequential decision and handoff |
| --- | --- | --- |
| [M0 Feasibility and foundations](milestones/M0-foundations.md) · W0 | Contract/fixture baseline, source proof, venue sampling, and regional OSRM smoke test start independently. | Publish `v1` fixture contracts and a timestamped competition-source decision and separate road bounds. The fixture baseline can land before credentials or coverage are settled. |
| [M1 Real schedules on the map](milestones/M1-discovery.md) · W0 with W1–W3 | Build the ingestion harness and provider adapters, venue catalog, and discovery UI against fixtures. Continue W4–W8 local tasks as their contracts land. | Real ingest → canonical venue publication → PostGIS read contract → integrated map/browser checks. |
| [M2 Manual road itinerary](milestones/M2-manual.md) · W0 with W4–W6 | Implement a deterministic validator, road cache and itinerary editor in parallel against fakes. W7 finance and W8 graph work continue. | Real roads → validator → saved itinerary and on-edit revalidation. Requires the real discovery flow at gate exit. |
| [M3 Optimized and priced alternatives](milestones/M3-optimization.md) · W0 with W7/W8 | Candidate search, comparison UI, queue worker, finance, and small exact-oracle tests proceed in parallel with M2 work as contracts allow. | Integrate frozen catalog candidates, road/validator and finance → worker → comparison → editable itinerary. |
| [M4 Prototype acceptance](milestones/M4-prototype.md) · W0 | Exports and revision handling can start from manual/finance artifacts. Browser, rights, failure-recovery and performance checks run independently once their fixtures exist. | Run integrated acceptance and replay in the same pinned environment. Gate the private pilot on the real workflow and the 13 acceptance checks. |
| [M5 Coverage and reliability](milestones/M5-expansion.md) · W0 | Rights and provider research can start early. After their local contracts stabilize, stage new competition adapters, golf sessions and parking enrichment independently. | Repeat coverage and compatibility checks per competition. Enable each via the competition registry when its own gate passes. |

The live-data release path runs through source access and venue reconciliation, real catalog and discovery, road and shared validation, then ranked alternatives and release evidence. The road/validator and finance tracks can become limiting if they finish after the live catalog. A late source lane only blocks its real-data consumers and release gates. Keep building with synthetic fixtures and switch to the authorized alternate route in the [data acquisition runbook](data-acquisition.md) once its rights and competition-wide coverage are demonstrated.

## Workstream handoffs and write boundaries

Each brief includes the tasks, local acceptance checks and receiving owner. [Shared contracts](shared-contracts.md) define the wire formats, invariants and ownership conventions. Paths in the briefs are intended implementation paths in an empty workspace.

| Owner | Handoff | Owns |
| --- | --- | --- |
| W0 | [Platform and integration](workstreams/W0-platform.md) | Shared schemas, migration registration, app/worker composition, infrastructure root and integrated tests |
| W1 | [Schedule acquisition and reconciliation](workstreams/W1-schedules.md) | Standalone Python CLI, competition/source registry, canonical revisions, scheduled retrieval and coverage reports |
| W2 | [Venue identity and spatial catalog](workstreams/W2-venues.md) | Venue identity and corrections, geocoding, parking enrichment, PostGIS read/candidate queries |
| W3 | [Discovery workspace](workstreams/W3-discovery.md) | Map, search controls, venue and event details, origin picker and bookmarks |
| W4 | [Road routing](workstreams/W4-routing.md) | OSRM build and adapter, directional travel estimates and route geometry |
| W5 | [Feasibility and timeline](workstreams/W5-feasibility.md) | Deterministic intervals, transitions, constraints, conflict codes and timeline arithmetic |
| W6 | [Itinerary editing, storage and export](workstreams/W6-itineraries.md) | Manual/editor UX and APIs, draft versions, revision impact, saved itineraries and export serialization |
| W7 | [Finance and assignments](workstreams/W7-finance.md) | Trip finances, compensation profiles, assignment status, expenses and financial UI |
| W8 | [Optimization and alternatives](workstreams/W8-optimization.md) | Candidate search policy, path solver, optimizer worker, result comparison UI and improve action |

## Execution ownership and context

The main agent owns and completed this planning assignment. The W0–W8 IDs describe prospective handoffs for a separately authorized implementation. W0 would remain the lead and merge owner. With delegation authorized, use one owner per workstream, initially at one level under W0. Keep W5 with a single validator owner and W8 with a single solver owner. Add only focused helpers with unique paths, such as a second provider adapter or a small-instance oracle. W0 owns milestone signoff and keeps shared decisions in versioned contracts. Workstream owners retain their own follow-ups when their local decisions are still relevant.

Prospective agent settings use the configurable default role. W1, W2, W4, W5 and W8 are `gpt-6.2-sol` / `high` because correctness depends on coverage, identity, routing, time, or search reasoning. W3 and W6 are `gpt-6.2-sol` / `medium` for cross-layer UI slices, and W7 is `gpt-6.2-sol` / `high` for arithmetic and optimizer integration. A focused read-only fixture or documentation helper can use `gpt-6-luna` / `medium`. Start a fresh owner or helper with `fork_turns: "none"` when the assigned brief, pinned contract, exact writable paths and verified checkpoint evidence are sufficient. Include the objective, decisions, current state, explicit scope exclusions where required by the task, acceptance evidence and receiving W0 or workstream owner. Reassess inheritance and runtime capacity at launch and describe each real spawn to the user as required by the workspace instructions. A prospective eight-workstream fan-out is a ceiling and need not launch as a batch.

For an authorized handoff, pass one workstream brief or milestone packet, its pinned contract revision, the target integration revision, and the actual evidence from its prerequisites. Use independent branches or worktrees with local tests. Record the diff or commit, commands/results, fixture or live-data provenance, known gaps, contract/migration requests, and the receiving owner in the return. W0 serializes shared-file changes and migration ordering. Parallel owners send migration drafts in their own namespaces. Route disagreements or dependency changes through W0 and update the contract before landing dependent changes.

## Audit decisions and release evidence

The [audit and decision register](audit-decisions.md) records the three reviews, corrections, defaults and outstanding user choices. W0 freezes v1 interfaces at M0. W6 releases its adoption port after draft persistence, independently of W8. The [M4 real-data playtest](milestones/M4-prototype.md) ties the 13 checks to a versioned trip.
