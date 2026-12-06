# A scorekeeper’s weekend in North Carolina

**Product and UI mockup · desktop and mobile · fictional trip.** Morgan has one confirmed Friday game in Raleigh. They want to know where to work Saturday, how much each option could earn, and whether there is enough time to make the next scorer’s table. They start with a home address and two days of availability. The destination emerges from the comparison.

The cities and time zones are real. The fixtures, venue names, assignments, fees, travel estimates, availability and revisions below are invented design data. The screens describe the planned product. The [implementation roadmap](README.md), [shared contracts](shared-contracts.md) and [M4 real-data playtest](milestones/M4-prototype.md) define the build and its release evidence.

## 1. Start in Discovery

```text
Sports Travel Planner       [Discovery]  [Compare]  [My routes]       [Settings]
Starting point               Available from            Available until       [Filters]
Home · Raleigh, NC ▾         Fri Dec 4, 3:45 PM EST ▾  Sat Dec 5, 10 PM EST ▾
Football · NCAA FBS ×        Basketball · NCAA Division I men’s ×             [Teams ▾]
┌─ Map ────────────────────────────────────────────┬─ Events in this area ──────────┐
│          ○ Greensboro      ○ Durham              │ Sort: Distance from Home ▾    │
│                                      ○ Wilson    │       Straight-line miles     │
│                          ◎ Home · Raleigh        │ Fri 4 · 6 PM EST · Raleigh    │
│                                     ○ Greenville │   Capital Court · Basketball  │
│ [Zoom +/−] [Back to Home] [Legend]    Attribution │ [Open venue]       [More …]   │
└──────────────────────────────────────────────────┴───────────────────────────────┘
[Saved pins]   [Plan selections]   [Start manual route]        [Explore route options]
```

Morgan chooses **Starting point → Saved locations → Home · Raleigh**. The picker also accepts an address or city, **Use current location**, or **Drop a pin**. Show the matched locality and zone before confirming. A denied device-location request leaves the other methods available. **Save location** stores a named private point. Choosing a new origin preserves the two absolute availability instants and redisplays them in the new zone. Prompt for an offset at a repeated local hour and for a different time at a nonexistent hour.

The trip runs from **Fri, Dec 4, 2026 at 3:45 PM through Sat, Dec 5 at 10 PM** in `America/New_York` (EST, UTC−05:00). The window spans departure through final release. Morgan enables NCAA FBS football and Division I men’s basketball, tries a team filter, then clears the team to see both sports. A list row gives the venue-local date/time, competition, fixture, venue/city, straight-line miles from Home and any selection or work status. Tap a row or marker to open the same details.

At national zoom the cluster number is the count of matching **events**. Activating a cluster zooms into its venues. Show “N events at V venues in this area” before pagination, with **Load more** and stable distance/ID ordering. Three fixtures at one venue count as three events and one venue. A separate **Location unresolved** group holds matching dated fixtures without verified points. Its rows have no marker or distance. Date-only games display **Time TBD**, using their local calendar dates. Unknown dates are available in data health and details.

Pan to Chicago or to a neutral venue overseas. Home stays in Raleigh, the list updates to the visible area, and the plan tray keeps its assignments. A Chicago row reading **6:00 PM CST · venue local** opens a detail reading **7:00 PM EST · trip time** for the same instant in December. The example regional road service cannot price or time a drive there. The event remains discoverable. Panning and filtering use catalog reads; a road estimate is requested when planning a leg. **Back to Home** restores the map center.

**Coverage** opens two independent readouts. **Schedule coverage** shows each competition, season/phase, published vs matched events, missing/extra counts, usable locations/times and last verification, including partial, stale, unpublished and independently verified zero slates. With summary-only evidence, show **Access: authorized · Published: 42 verified · Missing: Unknown** (illustrative). Show **0 published · verified empty** only after an independently enumerated empty reference agrees with a complete empty import. **Road coverage** shows the service polygon, network version, eligible directed pairs and reachability from Home. The catalog covers all published fixtures in the configured rolling 365-day or historical range, including neutral and international sites. The Carolinas–southern Virginia road graph is the regional pilot. The [competition register](source-register.md) lists FBS, NFL, Division I men’s basketball and NBA first, then FCS and PGA/majors, then World Cup, Champions League, Euros and Copa América, then Division I women’s basketball and WNBA. An unavailable competition remains visible with its coverage status. TGL is a future validation item. See the [acquisition runbook](data-acquisition.md) for source evidence and coverage denominators.

## 2. Pick work at a venue

```text
Capital Court · Raleigh, NC                             [Close]
Basketball      [Save venue ☆]     [Directions]     [Venue notes]
Address / map entrance · Associated teams · Official venue website
Parking   Free — verified · Restrictions · Official source · Verified date
Events in your timeframe
  Fri Dec 4 · 6:00 PM EST  Capital opener            [Details ▾]
  Public schedule  Scheduled · Start confirmed · Source / verified at
  My assignment    Confirmed ▾                       [Save event ☆]
  Route preference [No preference ▾]                 [Add to manual route]
```

Directions uses a verified coordinate or entrance. Venue notes and parking cost overrides are private. The parking row distinguishes verified free, conditional free with restrictions, credential-dependent, paid, and unknown. Show the official source link and verification date whenever available. Unknown parking opens **Enter parking estimate** in the assignment expense sheet.

| Morgan’s action | Visible result | Effect when planning |
| --- | --- | --- |
| **Save venue** at Capital Court and **Save event** for the Winston-Salem game | Two entries under **Saved pins**, one venue and one event. **Remove bookmark** reverses each independently. | Both bookmarks persist across visits. Neither adds a stop or preference. |
| Set **My assignment → Confirmed** for the Raleigh opener | “Confirmed work” appears beside the user’s work fee. The public game separately shows “Scheduled”. | W7 attributes the work fee to confirmed work. Unassessed, available or requested work remains projected; unavailable work is ineligible. Completed assignments remain in history. |
| Set **Route preference → Required** for Raleigh, **Preferred** for Greenville and **Excluded** for a fourth Saturday evening game in Raleigh | The plan tray lists one item per group with venue, date and **Change**. | Every valid option contains Raleigh. Greenville earns a preference bonus and may be omitted. The excluded game cannot enter any returned route. Changing a preference replaces the prior value. |
| **Add to manual route** for Raleigh and Greenville | A draft has two chronological stops. | Adding an optional stop commits it to the manual sequence. Its selection preference remains editable. |
| In a separate draft choose **Set as final event** on Greenville | “Required · Final” on Greenville, with a terminal flag on its map marker. | One terminal per draft. All assignments in that branch finish at or before this stop; sibling drafts and the original search keep open endpoints. Removing the final flag and changing its required status are explicit edits. |

The event menu always names its target. A tournament row opens one parent card with separately timed **Round 1**, **Round 2**, etc. **Add session** selects a specific shift with a parent and session ID. M4 exercises this on fixtures; live golf depends on its M5 source gate. A conditional playoff game and an unconfirmed start stay visible with their scheduling reason. A sourced user time or location override can resolve only the corresponding field.

## 3. Build a manual baseline

The first **Add to manual route** opens a new draft when none is active. Morgan adds Greenville to the same draft and names it **Raleigh + Greenville**. Before comparing routes, they open Greenville’s **Enter parking estimate**, enter **$12 · projected, unreimbursed**, and save the private assignment override. The selection tray and manual baseline now use that same assumption. The editor lives inside **My routes**. Its desktop header contains the name, version and validation state; below it sit the ordered timeline, a road map, and **Finances**. On a narrow screen the same header sits above **Timeline | Map | Finances**. Selecting a leg opens its baseline drive, distance, contingency, breaks, time zone and estimate source.

For the worked example each basketball assignment requires 60 minutes of setup, 135 minutes of game time and 30 minutes of teardown. The sample profile sets additional overrun to zero. Conservative work windows / billable work are 3h 45m per assignment. The illustrative road inputs below are directed estimates. Every positive leg reserves the greater of 15 minutes or 20% of baseline time, plus any required break.

| Directed leg | Road mi | Driving | Contingency |
| --- | ---: | ---: | ---: |
| Home → Capital Court, Raleigh | 8 | 20m | 15m |
| Capital Court → Greenville, direct | 81 | 85m | 17m |
| Capital Court → Durham → Chapel Hill | 28 + 12 | 35m + 25m | 15m + 15m |
| Capital Court → Wilson → Greenville | 49 + 38 | 60m + 45m | 15m + 15m |
| Capital Court → Greensboro → Winston-Salem | 80 + 32 | 90m + 40m | 18m + 15m |

For this example Morgan fixes Friday departure at 3:45 PM and Saturday departure at 8:30 AM in the manual draft and comparison inputs. Friday’s 3:45 PM departure reaches the Raleigh venue at 4:20 PM including contingency. The 5 PM required arrival leaves **40m slack**. The opener starts at 6 PM and releases at 8:45 PM. In the two-stop draft, Morgan reserves eight hours of overnight rest and leaves Raleigh at 8:30 AM Saturday. Direct arrival in Greenville is 10:12 AM, well before setup at 4:20 PM. The draft shows **2 assignments · 89 mi · 1h 45m driving · $487.90 projected net**, including the $12 parking assumption described below. Finish is the Greenville release at 8:05 PM; no return leg is charged.

**Settings → Travel rules** offers whole-hour daily driving from 1–16, default 12, continuous overnight rest in whole hours, default 8, and the break and contingency settings. Show the soft six-hour driving preference and the advisory 16-hour elapsed-duty warning separately from hard violations. Driving days split at 4 AM in the trip zone; the separate duty clock and continuous rest requirement span that boundary. At up to two hours of continuous driving, reserve a 15-minute break before more driving. This trip needs no en-route driving break.

The stop menu offers **Remove**, **Replace with nearby event**, **Adjust work window**, **Edit pay** and **Set as final event**. The leg menu offers **Edit departure** and **Change travel method**. Driving is automatic with a personal or rental vehicle. **Add fixed travel** collects method (e.g. rail or flight), departure/arrival points, dates, local zones, margins, cost and billing. A locked leg reserves both endpoints and its fare enters the ledger once. Changes immediately show **Checking changes…** while W5 validates and W7 reprices that draft version. A conflicting draft can be saved for repair.

| Action | What the traveler gets |
| --- | --- |
| **Recalculate** | Refresh roads, timeline, slack and finances for the same ordered assignments. |
| **Improve route** | Compare replacements or additions around required/final stops and fixed travel. |
| **Find more opportunities** | Keep every existing stop in order. In this example Wilson fits between Raleigh and Greenville for 6 extra miles and 20 extra driving minutes, adding $229.60 projected net. Preview the insertion. |
| **Explore alternatives** | Open a new comparison from the original search scope and selections. A branch’s final stop stays with that branch. |

## 4. Compare where Saturday could take Morgan

From the original **Discovery** tray Morgan chooses **Explore route options**. The summary reads “From Home · Dec 4–5 · reachable regions · 1 required · 1 preferred · 1 excluded · open destination”. **Generate routes** runs the three presets on the same frozen inputs. **Compare** keeps the origin and filters visible. Its upper pane shows the selected route’s road geometry with numbered stops and the Home symbol. Its lower pane aligns three cards; choosing a card highlights its road line and opens its timeline without changing the draft.

```text
Compare routes                                      Home · Dec 4–5 · Open destination
┌─ Selected route: East ─────────────────────────┬─ Why East? ────────────────────────┐
│ Raleigh ① ━━━ Wilson ② ━━━ Greenville ③       │ Keeps your preferred Greenville game.│
│ [Show West] [Show Triangle]     [Fit route]    │ Tightest connection: 35 min.        │
└───────────────────────────────────────────────┴─────────────────────────────────────┘
  Balanced · East          Maximize earnings · West        Minimize driving · Triangle
  $717.50 projected net    $724.00 projected net           $685.80 projected net
  95 mi · 2h 05m           120 mi · 2h 30m                 48 mi · 1h 20m
  [View details]           [View details]                  [View details]
                                    [Use selected route]
```

In this fixture Friday is common. On Saturday the first games in Durham, Wilson and Greensboro all start at noon, with 11 AM setup and 2:45 PM release. Their same-corridor second games start at 5 PM, 5:20 PM and 4:55 PM, respectively. The fixture’s off-corridor connections miss the corresponding setup windows. Every shown option satisfies the eight-hour rest and driving limits and ends at a different physical venue. In each card show **Feasible**, terminal city, stop sequence, work mix, driving, mileage, minimum slack, projected net and **View details** / **Use this route**.

| Card | Saturday stops after Raleigh | Assignments | Road mi / driving | Arrival margin at last stop | Work pay / travel pay / mileage reimbursement | Gross / costs | Projected net |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Balanced · East** | Wilson → Greenville (preferred) | 1 confirmed + 2 projected | 95 / 2h 05m | 35m | $695 / $25 / $38 | $758 / $40.50 | **$717.50** |
| **Maximize earnings · West** | Greensboro → Winston-Salem | 1 confirmed + 2 projected | 120 / 2h 30m | 15m | $698 / $30 / $48 | $776 / $52 | **$724.00** |
| **Minimize driving · Triangle** | Durham → Chapel Hill | 1 confirmed + 2 projected | 48 / 1h 20m | 35m | $675 / $16 / $19.20 | $710.20 / $24.40 | **$685.80** |

**Why this route?** East keeps the preferred assignment and leaves 35 minutes at its tightest connection. West earns $6.50 more but its last transfer has only 15 minutes. Triangle saves 45 minutes of driving against East and meets the three-assignment minimum-driving target. Under the versioned Balanced preset, all baseline driving in this example is paid. Its score is projected net less $25 per connection below 30 minutes, plus $10 per preferred stop (and less $25 per unpaid driving hour, zero here). The scores are East 727.50, West 699.00 and Triangle 685.80 in dollar-equivalent units. Scores belong under **Why**, outside the earnings line. The default minimum-driving floor falls to the largest feasible count below three when necessary; the card names that count.

All rows include the 8-mile origin leg. Work is $225 per assignment under the hourly profile except for the Greenville and Winston-Salem finales, with flat work fees of $245 and $248. Baseline driving pays $12/hour, mileage reimbursement is $0.40/mi and vehicle cost is $0.30/mi. Other expenses total $12 East, $16 West and $10 Triangle. The other-expenses totals are forecast parking, including Morgan’s explicitly entered $12 Greenville estimate. The worked weekend assumes no tolls, additional lodging expense or other billable travel. Each comparable total includes its assumptions.

**More routes for this objective** expands geographically distinct alternatives within a preset. When one route leads two presets, show one route with both labels. “Greenville omitted · conflicts with the chosen afternoon assignment” explains the unfilled preference in West and Triangle. Never quietly drop a requirement. If a budget expires, show **Partial search · 2 routes found** and offer a narrower scope or retry; a completed proof of conflicting required stops instead names both commitments. A route with unknown parking and no user estimate appears under **Incomplete costs**, with known subtotals and **Add estimate** instead of a comparable net rank. Selecting **Add estimate → Greenville parking** opens that assignment’s expense line. Saving the forecast runs a new comparison with the revised costs. The old result remains available as **Previous search**.

## 5. Adopt East and read the clock and ledger

Morgan selects **Use this route → Save as new route** and names it **Eastern scorekeeping weekend**. The preview lists the destination, ordered assignments, price assumptions and differences since generation. **Apply to existing draft** instead identifies the target and previews all changed stops, times and expenses. **Confirm route** calls W6 with the displayed fingerprint, expected target version if applicable, and an idempotency key. A change to the target or dependencies opens a refreshed preview. Returning to Compare leaves the immutable result intact.

```text
My routes / Eastern scorekeeping weekend               [Save]  [Export ▾]
Feasible · Eastern time (EST) · 3 stops · ends in Greenville
[Timeline]  [Map]  [Finances]                [Recalculate]  [More actions ▾]
Fri 4   ◎ Home → ① Capital Court · Confirmed work
Sat 5   ② Wilson · Requested work → ③ Greenville · Available work
        2:45 PM release → 45m drive → 15m contingency → 35m slack → 4:20 PM setup
Projected net $717.50     Gross $758.00     Costs $40.50      [View ledger]
```

| Trip timeline · EST | Interval | Duration |
| --- | --- | ---: |
| Fri 3:45–4:20 PM | Home → Raleigh. Drive 20m plus contingency 15m. | 35m |
| Fri 4:20–5 PM | Available margin before setup | 40m |
| Fri 5–8:45 PM | Raleigh setup, game at 6, teardown | 3h 45m |
| Fri 8:45 PM–Sat 12:30 AM | Unallocated time | 3h 45m |
| Sat 12:30–8:30 AM | Reserved uninterrupted rest | 8h |
| Sat 8:30–9:45 AM | Raleigh → Wilson. Drive 60m plus contingency 15m. | 1h 15m |
| Sat 9:45–11 AM | Available margin before setup | 1h 15m |
| Sat 11 AM–2:45 PM | Wilson setup, game at noon, teardown | 3h 45m |
| Sat 2:45–3:45 PM | Wilson → Greenville. Drive 45m plus contingency 15m. | 1h |
| Sat 3:45–4:20 PM | Available margin before setup | **35m** |
| Sat 4:20–8:05 PM | Greenville setup, game at 5:20, teardown and final release | 3h 45m |

**Elapsed trip 28h 20m** = 2h 05m baseline driving + 45m contingency + 11h 15m work + 6h 15m waiting (including available margins) + 8h rest. Other transit and driving breaks are zero. **Billable time 13h 20m** here includes work windows covered by the flat fees and eligible baseline driving. In this example committed time for net/hour uses the same work and driving intervals. Keep a flat fee as one fee, even when displaying its covered time.

| Finances · East | Basis | Amount |
| --- | --- | ---: |
| Confirmed work · Raleigh | 3h 45m × $60/h · assignment confirmed | $225.00 |
| Projected work · Wilson | 3h 45m × $60/h · assignment requested | $225.00 |
| Projected work · Greenville | Flat event fee · assignment available | $245.00 |
| Projected travel pay | 2h 05m of eligible baseline driving × $12/h | $25.00 |
| Projected mileage reimbursement | 95 mi × $0.40 | $38.00 |
| **Projected gross receipts** | $225 confirmed work + $470 projected work + $63 projected travel receipts | **$758.00** |
| Vehicle operating cost | 95 mi × $0.30 | −$28.50 |
| Parking forecast | Greenville override $12; other venues verified free | −$12.00 |
| **Projected net** | $758.00 − $40.50 | **$717.50** |
| **Net per committed hour** | $717.50 ÷ 13⅓ hours | **$53.81** |

The pay drawer edits hourly or flat work fees, minimums and billability of setup/game/teardown, drive pay, mileage and reimbursements, operating rates, per diem and expenses. Unknowns keep a reason and a blank amount. Clearing the $12 assumption yields **Known costs $28.50 + unknown Greenville parking · Net incomplete**. On Friday, before departure, Morgan prepays $9 for Saturday parking. With the receipt in hand, **Finances → Greenville parking → Record actual → $9.00** replaces the linked forecast. The estimated $12 remains in history. Current costs become $37.50 and projected net becomes **$720.50** ($54.04 per committed hour). Unconfirmed work keeps the trip’s projection label.

## 6. Save, reopen, review changes and export

1. **Save** records East’s edited version. **My routes** shows private rows with route name, dates, endpoint, last edit, feasibility, freshness and net or “Incomplete”. Open the manual baseline and East in turn from a fresh session. Each restores its own input, effective policy, selections, directed legs and assessment. Older explicit limits survive reload. **Saved pins** independently restores Morgan’s two bookmarks.
2. With the current feasible East version open, **Export** displays “Eastern scorekeeping weekend · selected revision · feasible · projected · assessed at [time]”. **CSV** contains the selected trip’s stops/legs and itemized financial lines with units and status. **Calendar (.ics)** provides one entry per timed assignment work window with stable identifiers, correct UTC/zone handling, venue location and snapshot status. Financial amounts are omitted by default. The chooser counts untimed assignments excluded from the calendar. **Print / save PDF** opens printable HTML with itinerary, warnings, assumptions and itemized finances. Include authorized attribution, revision/snapshot and freshness on exports in format-appropriate fields. The East financial export reconciles to $758.00 gross, $37.50 costs, $720.50 projected net. Only the permitted private trip data is included. Printable HTML is the generated artifact; the browser provides printing.
3. In a separate change scenario the Greenville fixture moves to a venue 90 driving minutes from Wilson. On return the approved version is still available. A notice first reads **Venue changed · checking affected legs…**. Without a traveler click W6 receives the catalog change, gets a new directed road estimate, and requests W5/W7’s current assessment. **Review changes** presents the old and new location, timing, slack, financial lines and reason. From the unchanged 2:45 PM release, 90m driving + 18m contingency yields 4:33 PM arrival, **13m after** the 4:20 PM required arrival. The current assessment says **Infeasible · travel gap**. Avoid promising a new net until the changed distance and costs are available.
4. **Keep saved version** retains the prior approval with its stale warning. **Edit route** lets Morgan replace the affected optional stop or revise their inputs and revalidate; a required or final ref remains visible until explicitly changed. **Review & apply** records a reviewed revision with its actual feasibility state. If another session edited first, show **This route changed · review latest version** and the changed fields. Exports identify the exact selected revision and its current known staleness; never present an old approved snapshot as newly validated. If the export can still serve the reviewed revision and assessment after another edit, download that selection. Otherwise show **Export review changed · choose a revision again**, refresh the revision list and wait for Morgan to select it.

## Screen states and responsive behavior

| Surface / state | What the traveler sees and can do |
| --- | --- |
| Discovery loading, filters changing | Keep the map frame and selections. Mark the list **Updating this area…** and replace results only for the latest query. A first load shows row placeholders and a text status. |
| No matches / unpublished / stale | **No matching events here** offers **Clear team filter**, **Zoom out**, or **Change dates**. An unpublished slate says **Schedule not yet published**. A provider outage displays retained last-good rows with their last verification time. Surface partial coverage even when the visible list is empty. |
| Unresolved data | A missing location appears in the text group. TBD start, conditional fixture and stale facts explain why planning is unresolved. A canceled, postponed or unavailable required assignment remains in the tray with its reason. **Review assignment** opens the exact ref. |
| Road unavailable or disconnected | **Outside road coverage**, **No road connection** or **Estimate unavailable** carries the affected endpoints. An unknown estimate yields **Indeterminate** where needed. Offer a typed manual leg or a different stop. If only geometry is missing, show stops and the leg table with **Road line unavailable**. A verified identical point can show a sourced zero leg. |
| Calculation/job pending or failed | Keep the draft editable and show **Checking version…**. Compare shows **Queued**, **Searching**, **Ready**, or **Search failed · Retry**. A previous result keeps its own snapshot label. Slow earlier responses cannot replace newer results. Partial search, no valid route and no eligible opportunities have different messages. |
| Infeasible / no comparable price | Mark the two conflicting intervals and the minutes short. Save remains available; **Edit stop** and **Inspect leg** go to the cause. When validation succeeds but pricing is incomplete, retain **Feasible** beside **Costs incomplete** with an editable unknown. |
| Empty library / disconnected session | **My routes → Start manual route** and **Saved pins → Explore events** lead back into the workspace. If the service cannot confirm a save, keep edits visible with **Save unconfirmed · Retry** and reconcile the version on reconnect. |

**Visual and input specification.** Use the source sketches’ compact charcoal surfaces, pale geographic base map, blue action buttons, orange opportunity dots, numbered route stops, and green financial emphasis. Proposed tokens are canvas `#111417`, panel `#20252A`, primary text `#F5F7FA`, muted text `#C0CBD3`, primary button `#1955BB` with white text, and positive amount `#70D9A1` on dark panels. Use a system sans, 20–24 px section titles, 16 px primary text, 14 px labels and tabular numerals for money and times. Place event title and time above secondary metadata. Reserve high-emphasis buttons for the current action.

Use adjacent panels while their content fits at the current text size. When space runs short, preserve reading, action and focus order as the panels stack or switch to tabs.

Use a ringed Home marker, circle + count for clusters, orange dot for available venues, a bookmark glyph for saved items, R/P/× badges for required/preferred/excluded, and numbered stops with a flag on the explicit terminal. Layers can coexist on a venue. Use distinct line patterns and labels for each compared corridor, with a wide contrasting casing against the basemap. Only show directed, version-matched road geometry. Preserve map attribution. Text badges, icons and signs convey feasibility, freshness, risk, costs and losses independently of hue.

| At desktop widths | At phone widths |
| --- | --- |
| Persistent mode tabs, trip toolbar and side-by-side map/list. Open venue details in a side panel with return focus to the invoking row or marker. | Compact trip summary opens **Edit trip**. **Map / List** controls share the same query. Marker opens a bottom sheet with event rows and actions; expand it or use the equivalent list, then return to the same place. |
| Comparison cards align on shared metrics; map is above or beside them. Ledger and timeline can share a split view. | Show a stacked set of cards with the same labeled metrics, selected route first only after explicit selection. Use **Show route on map** and **Back to comparison**. Editor tabs retain scroll position. |
| Mouse, keyboard, and screen-reader users can reach every operation through labeled list rows or buttons. | Provide at least 44 × 44 px tap targets, safe-area spacing and an always reachable sheet close button. Support 200% zoom and reduced motion without losing route actions. |

Support keyboard-operated filters, map zoom buttons and the equivalent event list, visible focus, Escape to close, focus return, table headings and live status announcements. Selecting a route announces its endpoint, stop count, slack and net status. Announce settled list counts once per query; repeated pan events should not interrupt reading. Offer a text leg list for each polyline and a text field alongside any map-only point picker.

## State ownership and implementation checks

| Surface / prototype check | Contract and owner | What to demonstrate |
| --- | --- | --- |
| Catalog and venue, P1–P2 | W1 `ScheduleProvider`, source batches/receipts and revisions; W2 `resolveVenue`, canonical IDs/point versions. W0 rights/fixture and release integration. | Import real FBS and men’s basketball across all markets for the authorized date range. Draw the M4 itinerary cohort from that catalog and retain unlocated rows. Fictional numbers above are design fixtures. |
| Map, filters, origin, pins, P3–P6 | W2 `CatalogReader.search/getEvents`, W3 discovery/detail, `/origins` and `/pins`. | Pan off-screen, filter each dimension, sort by geodesic distance, reopen separate bookmarks/saved origin. Observe international schedule visibility beyond the road area. |
| Selection, directed travel and editor, P7–P9 | W6 `PlanInput.SelectionSet` and draft API; W4 `TravelEstimator.estimate/geometry`; W5 eligibility, `advance`, `validate` and fixed commitments. | Complete manual sequence, conflict and unknown cases. Display actual directed road geometry and preserve off-screen requirements. |
| Compare and terminal branches, P10–P11 | W2 `candidateSnapshot`; W0 leased jobs; W8 `/optimization/jobs`, frozen manifests, shared W5 validation and W7 pricing; W3 overlay. | Compare three different geographic options on one input, inspect an omitted preference and prove an explicit final stays in its branch. |
| Finance, P12 | W7 `price(timeline, profileSnapshot, assignmentStates, expenses)`; W6 private expense edits. | Reconcile card, ledger and export; switch forecast to actual and verify a missing price changes ranking eligibility. |
| Save, adoption, changes and exports, P13 | W6 `/itineraries/adopt/preview`, `/itineraries/adopt`, private versioned draft/list/validate/export; W1/W2 `CatalogChange`, W0 outbox and worker. | Adopt, save two drafts, reopen in a new session, review the automatic changed assessment and export the intended snapshot in three formats. |

**State lifetime.** Keep the active tab, viewport, selected marker, open sheet and highlighted comparison card as view state. Keep origin, exact availability, policy, filters/search scope, compensations and preferences in the appropriate plan or named user resource. Capture ordered stops, final ref, overrides, locks and last assessment per draft. Persist private pins, named locations and assignment states independently. Server-owned snapshots carry the catalog/data watermark, event and point revisions, road graph and estimates, profile, assignment, expense, validator, objective and schema versions. Restoring a saved route starts with that version and its latest derived assessment.

**Returning to a screen.** On **Compare → Discovery**, restore the last viewport, filters, visible list position and plan tray. On **My routes → Compare**, restore the last result group and highlighted card with its generation timestamp. A draft edit does not rewrite that group. When search inputs have changed, label the old result **Previous search** and offer **Generate updated options**. After a new session, **My routes** and **Saved pins** load server-owned records. Restoring the prior viewport or comparison highlight across sessions is optional presentation state.

**Adopted workflow defaults.** The [decision register](audit-decisions.md) records these rules. The [workflow contracts](shared-contracts.md#workflow-contracts) define the data each screen receives.

| Interaction | Default behavior | Owner and acceptance |
| --- | --- | --- |
| Review and export | Show the approved snapshot beside its current assessment. Export the reviewed selection or reopen the chooser on conflict. | W6 and W0 verify an intervening edit at M4. |
| Coverage detail | Show the verified denominator, access status and **Unknown** for unavailable counts. Require independent evidence for a verified empty slate. | W1 supplies evidence, W2 passes it to W3 and W0 checks M1. |
| Incomplete comparisons | Identify the missing assignment cost and offer **Add estimate**. Keep the route in **Incomplete costs** until a fresh comparison can rank it. | W7 supplies expense lines, W3/W6 bind the edit and W8 regroups at M3. |
| Export contents and layout | CSV and printable HTML include itemized finances. Calendar defaults to timed work windows, location and snapshot status. Reflow panels when content needs more room, preserving control order. | W6/W7 check serialization and W3/W0 check accessible reflow at M4. |

The source sketches inform the map shell, venue sheet, comparison cards, intermediary stops, golf sessions, financial calculator and timeline. Their matrix-cost calculator is an operator planning illustration. The prototype checklist maps to the table above, and the feasibility/risk summary informs data-health and coverage reporting. The original sketches’ example figures and schematic lines are distinct from this trip’s ledger and directed road geometry.
