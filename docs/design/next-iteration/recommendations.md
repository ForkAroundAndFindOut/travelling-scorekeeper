# Current direction: direct route builder

The current mockup replaces the earlier three-stage visual concepts with a game-first route builder. Open the four fixed viewport examples:

- [Desktop: feasible](desktop-feasible.html) · [Desktop: conflict](desktop-conflict.html), 1440 × 900 CSS pixels.
- [Phone: feasible](mobile-feasible.html) · [Phone: conflict](mobile-conflict.html), 390 × 844 CSS pixels.

Scroll inside each frame. The scenario button switches examples, and the URL query identifies the selected scenario. Starting point and availability remain visible above the route. Each unselected game has **Add to route**; games appear in the current route with driving times and arrival times. On phone, the games appear first with section jumps to and from the route; DOM and visual order match. Move controls have 44-pixel minimum height.

The standalone mockup implements add, remove, reorder buttons, desktop drag and drop, reset, scenario switching, and optimization using three fictional games and a fixed matrix of fictional driving times. Automatic mode enumerates orders and chooses the feasible one with the least driving. If no order fits, it preserves all games and chooses the order with the least total lateness, then fewer late stops, then less driving; it names each affected leg and minutes late. A manual move pins the order, and adding a game appends it without disturbing that order until **Optimize order** is selected. Each change immediately recalculates the illustration. Removing a game is a separate explicit action. The sample assumes each game retains its full work duration when late; this is a design rule for demonstration, not a production scheduling policy.

The feasible example has two games, 75 minutes of driving, and a 1:30 PM finish. The conflict example keeps three games. Capital to Valley arrives 15 minutes late, and Valley to Pine arrives 35 minutes late. Chrome checks covered the rendered desktop and phone states, Move up and Move down, adding after a manual move, retaining conflicting games, optimizing, switching scenarios, and the mobile jump to the current route. A scripted check exercised the drag handlers in both directions. A complete physical pointer drag remains unverified. Review and export, filters, and trip-setting edits are illustrative controls. The fixture audit below describes the running app before this proposed redesign.

---
# Next-iteration design review

## Scope and evidence

The initial design review followed the existing Find games, Compare routes, and Edit and export stages. It preceded the direct route-builder mockups above.

The specialist used the running fixture app in Chrome at 1440 × 900 and 390 × 844 CSS pixels. The fixture supplies the schedule, basemap, and road data for this design pass.

## Observed steps

1. **Find games — workable but setup-heavy.** Desktop opened with trip settings and five filters ahead of the map and results; at phone width the same material extended beyond the initial screen. The desktop game opened a detail dialog and the required checkbox updated its selection state. On phone the Football filter could be set and cleared; the required selection remained visible in the result's accessible text.
2. **Compare — useful metrics, difficult first scan.** Explore route options queued a search and returned a feasible candidate with driving, projected net and tightest connection. Expanding “More routes for balanced” revealed a second option. At desktop width the first viewport after transition showed settings and a large map, while the route cards sat lower. The grouped objective labels and collapsed alternatives made cross-option comparison less direct. Phone navigation reached the same results and expanded an alternative.
3. **Choose and adopt — completion possible, transient technical content.** Use this route opened a suggested-route review. Before names resolved, event identifiers and change keys such as `financeFingerprint` appeared; names subsequently resolved. Adopt suggestion saved a new route. This was seen on both widths; timing and persistence need further diagnosis.
4. **Edit and save — functional, dense.** Separate new fixture drafts were named Design review desktop and Design review mobile and saved as revision 2. The phone view stacked saved-route choices, route editor, assignments and settings. Raw identifiers briefly reappeared while the post-save assessment was pending.
5. **Review/export — functional, terminology and context can improve.** Selecting revision 2 exposed current assessment, estimated net, ledger and CSV/HTML/calendar controls. Two CSV download actions produced two 1,551-byte files in Downloads at the corresponding times. The browser download-event listener timed out for the desktop click, so the files were confirmed by name, size and timestamps rather than a captured event handle or content inspection. The phone modal fit in the viewport, with long machine-formatted timestamps wrapping.

## Prioritized recommendations

1. **Keep one next action visible at each stage.** Put “Explore route options” beside a compact selection summary. Give each option a “Use this route” button. Switch the editor action from “Save changes” to “Review & export” after saving. On phone, keep the action and brief status in a bottom bar that respects safe-area and keyboard insets. See steps 1–4.
2. **Move comparable route cards before the map.** Align projected net, game count, driving, finish and tightest connection across options. Show useful differences from the selected route. Stack complete cards on phone and keep the map and timeline one action away. See step 2.
3. **Summarize the trip in a compact row.** Show origin, local availability, and required, preferred and excluded counts. Make settings and filters expandable, with a visible result count and reset. Label event filters, trip availability, straight-line distance and road distance where each applies. See step 1.
4. **Show meaningful loading states.** Retain game labels where available and use “Loading game details…” while names resolve. Translate changed-input keys into understandable reasons, announce progress and provide retry on failure. See steps 3–4.
5. **Put risk and confidence beside the metrics.** Show feasibility with an explicit warning for short connections, label projected work and net amounts, and expose the assumptions behind each estimate. See steps 2 and 5.
6. **Clarify save and export status.** Show whether the draft is saved alongside the revision and assessment freshness. Default the review to the latest saved revision and offer access to earlier versions. Format dates in local time, label forecasts and show each download outcome. See steps 4–5.
7. **Group advanced controls below the timeline.** Start with named games and the actions used to edit them. Group manual IDs, fixed travel, travel rules and the detailed ledger in clearly titled sections. See step 4 and the existing workflow design document.

## Design rationale and behavior

The mockups preserve the product's deep green, off-white workspace, rounded panels, local time and travel metrics. The mobile layout stacks content and keeps the next action reachable. The desktop layout aligns the competing options. Each screen uses fictional games and values.

Empty results should identify active filters and offer a reset. Loading states should identify the operation and offer retry after an error. Saving should distinguish unsaved, saving, saved and failed. Export should show the selected revision and the download outcome. Use semantic headings, native labels, visible focus, 44-pixel touch targets, keyboard-operable controls and text alongside color for selected and warning states. Future accessibility checks should include announcements, keyboard order, zoom, contrast, motion and safe-area behavior.

## Limitations

The specialist inspected screenshots in the live session. The capture interface lacked a documented local save option. The phone pass used a responsive browser viewport. Touch ergonomics, the OS keyboard, assistive technology, full keyboard access and accessibility conformance still need device-level testing. The phone pass reused the fixture selection and tested changing and clearing the sport filter. Desktop filtering and a fresh required-game selection on phone remain unverified.


