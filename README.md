# Ostriv AI Governor

An offline-first Windows assistant for observing and eventually managing an Ostriv settlement.

## Current prototype

This version captures the primary monitor and performs **offline OCR (text recognition)** on a recent frame approximately every 3 seconds. The OCR panel shows detected text, confidence scores, and approximate positions. It also makes an initial attempt to read Ostriv's top HUD using the observed positions for month, year, population, and treasury.

- Live preview target: 15 FPS, downscaled to a maximum of 960×540.
- Screen capture runs on a background thread.
- OCR runs on a separate background thread using RapidOCR and ONNX Runtime.
- OCR models and runtime are bundled into the Windows build so recognition can work offline.
- The Analyze current frame now button requests an immediate scan.
- Full-resolution screenshots can still be saved.
- Screenshots and timestamped OCR observations are saved outside the install folder under `%LOCALAPPDATA%\\OstrivAIGovernor`, so replacing the downloaded app does not erase this data.
- Observation history is stored as local JSON Lines (`observations.jsonl`) and automatically rolls over to one backup file after reaching 10 MB. It records the recognized HUD, trade-panel summary, and OCR text for later trend analysis.
- Recognized event signals are also saved in `event_history.json`, with first/last-seen timestamps and the number of OCR scans that detected each signal. The dashboard shows the 15 most recently seen event records; historical detections may already be resolved, so check the live event panel before acting.
- A learning review queue saves repeated, high-confidence OCR text that may represent unfamiliar interface elements. Each candidate includes its approximate screen position, confidence, and observation count. Candidates are explicitly marked **unverified**; the app does not invent meanings or automatically promote guesses into shared knowledge.
- A versioned `knowledge_base.json` is included in the Windows package as the shared game-knowledge foundation. It is deliberately seeded with an empty verified-concepts collection until Ostriv mechanics have been confirmed during development. Player-specific observations remain in `%LOCALAPPDATA%` and are not silently shipped to other users.
- Pause/Resume observation and F8 pause are available.
- The first game-specific HUD parser displays the in-game month/year, population, and treasury. It uses approximate screen coordinates observed at 1920×1080 and should be validated against additional saves and screen layouts.
- An initial trade-screen parser recognizes the observed import/export layout, trading partner, travel/visit timing, spending and quantity limits, and goods listed under Offers and Demands. It is calibrated to the user's observed 1920×1080 layout and must be validated in-game.
- The confirmed “Storage is full” icon is a building-level condition that can appear at warehouses, trading posts, and trading docks. It is not yet automatically detected or acted upon.
- Food, wood, other resources, and most building statuses are not yet classified.
- The app does not click/type, make settlement decisions, or autonomously control Ostriv.
- It does not modify Ostriv saves.

OCR is an initial recognition layer, not a guarantee that every number or label will be read correctly. Do not use OCR output as the sole basis for consequential game actions.

## Running

Extract the entire Windows build folder and run `OstrivAIGovernor.exe`. Keep the accompanying `_internal` folder beside the executable.

## Learning-first development direction

During development, unfamiliar Ostriv interface text is collected for review. Verified discoveries can then be added to the shared, versioned knowledge base and shipped in later releases. The local review queue is development evidence, not a finished self-training AI: OCR text alone cannot establish what a button, icon, or mechanic means.

## Next development stages

1. Validate the month/year/population/treasury parser across different game states and UI layouts.
2. Validate trade-screen parsing and identify food, wood, other resources, building status, and alerts.
3. Track values over time and store settlement state locally.
4. Add a decision engine, then carefully verified game controls.
