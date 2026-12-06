# Ostriv AI Governor

An offline-first Windows assistant for observing and eventually managing an Ostriv settlement.

## Current prototype

This version captures the primary monitor and performs **offline OCR (text recognition)** on a recent frame approximately every 3 seconds. The OCR panel shows detected text, confidence scores, and approximate positions.

- Live preview target: 15 FPS, downscaled to a maximum of 960×540.
- Screen capture runs on a background thread.
- OCR runs on a separate background thread using RapidOCR and ONNX Runtime.
- OCR models and runtime are bundled into the Windows build so recognition can work offline.
- The Analyze current frame now button requests an immediate scan.
- Full-resolution screenshots can still be saved.
- Pause/Resume observation and F8 pause are available.
- OCR output is raw detected text only. It is not yet reliably classified as food, wood, population, building status, or warnings.
- The app does not click/type, make settlement decisions, or autonomously control Ostriv.
- It does not modify Ostriv saves.

OCR is an initial recognition layer, not a guarantee that every number or label will be read correctly. Do not use OCR output as the sole basis for consequential game actions.

## Running

Extract the entire Windows build folder and run `OstrivAIGovernor.exe`. Keep the accompanying `_internal` folder beside the executable.

## Next development stages

1. Collect screenshots from real game states and measure OCR accuracy.
2. Identify and classify Ostriv-specific HUD fields and alerts.
3. Track values over time and store settlement state locally.
4. Add a decision engine, then carefully verified game controls.
