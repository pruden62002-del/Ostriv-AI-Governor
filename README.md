# Ostriv AI Governor

An offline-first Windows assistant for observing and eventually managing an Ostriv settlement.

## Current prototype

This version captures the primary monitor and performs **offline OCR (text recognition)** on a recent frame approximately every 3 seconds. The OCR panel shows detected text, confidence scores, and approximate positions. It also makes an initial attempt to read Ostriv's top HUD using the observed positions for month, year, population, and treasury.

- Live preview target: 15 FPS, downscaled to a maximum of 960×540.
- Screen capture runs on a background thread.
- OCR runs on a separate background thread using RapidOCR and ONNX Runtime.
- The OCR image is scaled to fit a 1600×900 reference size; smaller captures are upscaled with aspect ratio preserved, and parser coordinates are normalized to that reference.
- OCR models and runtime are bundled into the Windows build so recognition can work offline.
- The Analyze current frame now button requests an immediate scan.
- Full-resolution screenshots can still be saved.
- Screenshots and timestamped OCR observations are saved outside the install folder under `%LOCALAPPDATA%\\OstrivAIGovernor`, so replacing the downloaded app does not erase this data.
- Observation history is stored as local JSON Lines (`observations.jsonl`) and automatically rolls over to one backup file after reaching 10 MB. It records the recognized HUD, trade-panel summary, and OCR text for later trend analysis.
- Recognized event signals are also saved in `event_history.json`, with first/last-seen timestamps and the number of OCR scans that detected each signal. The dashboard shows the 15 most recently seen event records; historical detections may already be resolved, so check the live event panel before acting.
- Pause/Resume observation and F8 pause are available.
- The first game-specific HUD parser displays the in-game month/year, population, and treasury. Its positions were calibrated from 1920×1080 screenshots and are normalized across capture sizes; other game layouts and aspect ratios still need validation.
- An initial trade-screen parser recognizes the observed import/export layout, trading partner, travel/visit timing, spending and quantity limits, and goods listed under Offers and Demands. It is calibrated to the user's observed 1920×1080 layout and must be validated in-game.
- The confirmed “Storage is full” icon is a building-level condition that can appear at warehouses, trading posts, and trading docks. It is not yet automatically detected or acted upon.
- Food, wood, other resources, and most building statuses are not yet classified.
- The dashboard includes an offline, deterministic town-review layer that ranks current-scan events and resource warnings, shows the evidence behind each finding, and suggests what to inspect next. It does not infer hidden state or issue game actions.
- The app does not click/type, make settlement decisions, or autonomously control Ostriv.
- It does not modify Ostriv saves.

OCR is an initial recognition layer, not a guarantee that every number or label will be read correctly. Do not use OCR output as the sole basis for consequential game actions.

## Running

Extract the entire Windows build folder and run `OstrivAIGovernor.exe`. Keep the accompanying `_internal` folder beside the executable.

## Local Windows build and verification

With Python 3.11 installed, run `powershell -ExecutionPolicy Bypass -File .\local_build.ps1` from the repository folder. The script creates a local `.venv`, installs the app and PyInstaller dependencies, checks Python syntax, runs all unit tests, and builds the Windows app under `dist\OstrivAIGovernor\`. The first run downloads dependencies; later runs reuse the virtual environment. Use `-SkipInstall` to reuse installed packages, or `-TestsOnly` to skip packaging. GitHub Actions is manual-only so ordinary pushes do not wait for hosted Windows runners.

## Learning-first development direction

During development, unfamiliar Ostriv interface text is collected for review. The shared, versioned `knowledge_base.json` now includes an initial set of source-documented facts from official Alpha 5 developer updates, including crop timing rules, winter crops, warehouse linking, farm storage, livestock water use, salary statistics, and selected interface behavior. Each entry records its source, date, confidence, and version scope. The bundle also records unresolved questions where exact values or the player's installed hotfix still need confirmation. The local OCR review queue is development evidence, not a finished self-training AI: OCR text alone cannot establish what a button, icon, or mechanic means. Features described by the developer as upcoming Alpha 6 are not treated as current Alpha 5 mechanics.

## Offline decision review

The structured review engine is implemented in `decision_engine.py` and is covered by isolated unit tests. It consumes only current-scan event detections and parsed resource rows. Explicit zero and unknown OCR values remain distinct; cumulative counters are not converted into rates; resource category totals are not summed with component rows. Findings are inspection prompts with evidence and confidence labels. This is not autonomous town management and no mouse/keyboard controls are enabled.

## Next development stages

1. Validate the month/year/population/treasury parser across different game states and UI layouts.
2. Validate trade-screen parsing and identify food, wood, other resources, building status, and alerts. Construction queue state must distinguish active projects from paused queued projects.
3. Track stock levels and changes in cumulative production/trade/consumption counters between observations; these are deltas, not rates unless elapsed in-game time is known. Aggregate category totals must be kept separate from individual goods.
4. Add a decision engine, then carefully verified game controls.

## Labeled OCR screenshot benchmark

The screenshot benchmark measures parsed date, population, treasury, selected resource cells, and trade-panel fields against labels written for screenshots. Copy `tests/fixtures/ocr_benchmark/manifest.example.json` beside the screenshots you want to evaluate, rename it `manifest.json`, and replace the example labels with values read from each screenshot. To label resource rows, add a `resources` object under `expected`, for example `"resources": {"Firewood": {"Stored": 12956, "Produced": 142000}}`. To label trade data, add a `trade` object, for example `"trade": {"type": "Import", "partner": "Merefa", "travel": "distance: 19 days"}`. Keep screenshots and the manifest together in a local folder; do not add private town screenshots to Git. Run:

```powershell
python .\ocr_benchmark.py C:\path\to\your\benchmark\manifest.json
```

The command reports each field match and overall field accuracy. Exit code 0 means every labeled field matched, 1 means at least one field missed, and 2 means the benchmark could not run. An empty manifest is intentionally not treated as a passing benchmark. HUD fields, resource cells, and normalized trade-panel summary fields are supported.

## Persistent town state

The app maintains a local `town_state.json` snapshot with observed game date, population, treasury, resource rows, trade-panel status, and detected events. Fields retain their last-observed timestamps. Missing OCR values remain unknown, and incomplete resource scans do not replace the last valid resource snapshot. This is observation and history only; it does not control Ostriv.


### Town trend history

The town snapshot also records scan-to-scan changes in population and treasury when both observations are available. These are raw differences between observations, not rates or causal explanations; repeated identical scans do not create change events.


### Observation freshness

The persistent town snapshot labels each observation as fresh (up to 5 minutes), aging (over 5 and up to 30 minutes), stale (over 30 minutes), or never observed. These labels describe the age of the last successful OCR observation, not whether the underlying game value is correct or whether the game itself has changed. The displayed age is recalculated whenever the town snapshot panel is refreshed.


### Workforce and construction signal tracking

The persistent snapshot separates recognized workforce-related warnings (worker shortage, illness, death, and delivery-cart shortage) from explicit construction-completion messages. It stores only phrases detected in the current OCR scan and timestamps that scan. An empty signal list does not mean the workforce is healthy or the construction queue is empty. The app still does not read active/paused queue rows reliably, and it does not automatically resume paused projects.


## Diagnostic export

Use **Export diagnostics…** to create a ZIP containing available town-state, resource-trend, event-history, construction-queue, cursor-calibration, learning-queue, learning-notebook, and OCR observation files. Screenshots, game saves, executables, and configuration secrets are excluded. OCR observations and town snapshots may still contain in-game settlement information; review the ZIP before sharing it. Export is local and does not upload anything.


### Construction queue observation model

The app now has a conservative data model for future construction-queue recognition. It distinguishes active, paused, and unclassified rows, retains the last complete view when a later scan is empty or ambiguous, and records observation freshness and optional OCR confidence. This is groundwork only: no uncalibrated screen positions or guessed OCR phrases are used, and the live app does not yet populate this model from the game. It never resumes projects.


The dashboard includes a construction-queue status panel. Until a calibrated queue observation is available, it explicitly reports that the queue has not been observed; it does not infer active or paused projects from general screen OCR.


### User-driven tooltip cursor calibration

Press **F9** while the pointer is over a game element whose tooltip you want the Governor to inspect later. The app records the current screen coordinates and timestamp in its local data folder. It does not move or click the pointer and does not trigger a tooltip scan. This is calibration groundwork only; automatic tooltip observation is not enabled.


### Manual tooltip scan

After hovering over a calibrated game element long enough for its tooltip to appear, press **F10** or click **Scan tooltip now**. The Governor immediately OCR-scans its latest captured screen frame using the normal offline pipeline. The pointer is not moved and no click is sent. The scan may still miss a tooltip if it has not appeared yet or is obscured; calibration currently records a position but does not automatically target or crop around it.


### Tooltip-area OCR observations

After saving a cursor position with F9, press F10 to OCR the latest captured frame and retain readable tokens within a 520×340-pixel neighborhood around that screen position. Coordinates are mapped from the downscaled OCR image back to the original display. Results are saved locally in `tooltip_observations.jsonl` and shown as **unverified nearby OCR**. Proximity does not prove that text belongs to a tooltip; no mechanic is inferred or promoted to shared knowledge. No mouse movement or click occurs.


### Verified knowledge reference suggestions

Manual tooltip-area scans are compared against the shipped knowledge base using direct normalized label overlap only. Matching entries are displayed with their source, evidence type, confidence, and version scope. These are candidate references, not proof that the nearby OCR came from that UI element; proximity and text overlap never create or promote a new game mechanic.


### Tooltip knowledge-match audit

Manual calibrated-region scans now append direct label-overlap matches to `knowledge_match_audit.jsonl` in the local app-data folder. Each record preserves the observed OCR text, matched knowledge-base ID, source, version scope, evidence type, confidence, timestamp, and an explicit `unverified_candidate` status. The audit is included in diagnostic exports. It does not change the shared knowledge base, verify that nearby text is a tooltip, or infer a game mechanic.

### OCR temporal consistency
The OCR panel now compares normalized text labels across a rolling five-scan window. Labels repeated in at least three separate scans are marked as recurring; labels seen only in the current window are marked as new. Duplicate detections within one scan count once. This helps distinguish persistent interface text from one-frame OCR noise, but recurrence does not prove that a reading is correct or identify its game meaning. The tracker saves a bounded five-scan history to `ocr_stability_history.json` in the local app-data folder, so recurrence can continue across an app restart. Only observations from the last 15 minutes are restored; older or malformed history is ignored. This remains a text-consistency signal, not verification of OCR correctness or game meaning.




