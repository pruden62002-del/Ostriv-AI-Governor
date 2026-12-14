# Architecture and safety roadmap

## Offline-first design
- Local screen capture, OCR/vision, state tracking, SQLite memory, baseline decisions, and input control are intended to run locally.
- Optional cloud reasoning may assist only while online. The local governor must continue operating without it.
- No cloud API key is required for the offline observation prototype.

## Current phase
Phase 1 is observation-only. It captures the primary display, can freeze the latest frame with F8, displays a preview, and saves screenshots. It does not click, type, interpret the game, or make decisions.

## Safety requirements before automation
- Begin in observation-only mode and validate recognition against real game screens.
- Never act on uncertain readings; pause and request attention instead.
- Use short action batches and re-observe after each batch.
- Verify consequential actions and provide an emergency stop.
- Keep settings and local data separate from application binaries.
- Test on copies or fresh saves before unattended use.
- Do not depend on reading game process memory or modifying save files.

## Planned phases
1. Observation dashboard and screenshot capture.
2. Local OCR/vision and structured settlement-state tracking.
3. Offline decision engine and persistent SQLite memory.
4. Carefully gated mouse/keyboard control with verification and emergency stop.
5. Optional online cloud advisor and signed/versioned application updates with backup and rollback.
