# Ostriv AI Governor

An offline-first Windows assistant for observing and eventually managing an Ostriv settlement.

## Current prototype

This version is **observation-only**. It does not yet read game resources, make decisions, click/type, or autonomously control Ostriv.

- Captures the primary monitor on a background thread.
- Targets a 5 FPS live preview.
- Downscales the live preview to a maximum of 960×540 to reduce GUI rendering work.
- Keeps each captured frame at full resolution in memory; the screenshot button saves the full-resolution frame.
- Includes Pause/Resume observation and F8 to pause quickly.
- Does not modify Ostriv saves.

## Running

Extract the entire Windows build folder and run `OstrivAIGovernor.exe`. Keep the accompanying `_internal` folder beside the executable.

## Next development stages

Game UI recognition, settlement state tracking, decision-making, and carefully verified game controls are future work. They are not present in this prototype.
