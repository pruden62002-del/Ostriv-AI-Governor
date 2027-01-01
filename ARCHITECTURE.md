# Architecture and autonomy roadmap

## Current architecture

Ostriv AI Governor is a local Windows desktop application built with PySide6. It is designed to work offline and does not require a cloud API key.

1. `CaptureWorker` captures the primary monitor and publishes a downscaled preview.
2. `OCRWorker` runs RapidOCR with ONNX Runtime on a background thread. It processes recent frames on a timer or when a scan is requested.
3. Ostriv-specific parsers read the top HUD, trade panel, and Stats > Resources panel from OCR text and approximate screen positions.
4. Event recognition, resource review, town-state tracking, and the deterministic decision review operate on extracted OCR observations. Findings include evidence and inspection prompts; they do not issue game actions.
5. Local JSON/JSONL files retain observations, town state, event history, review notes, and calibration data under the user's local application data directory. The shared `knowledge_base.json` contains version-scoped, sourced references and is separate from player-specific state.
6. PyInstaller packages the app and its offline OCR runtime for Windows. `local_build.ps1` is the local verification and packaging entry point; the GitHub workflow is manual-only.

## Current limitations

- OCR and game panel parsing are prototypes. Coordinates are normalized to a 1600x900 reference, and smaller captures are upscaled with aspect preserved. Layouts beyond the current 16:9 reference still need representative screenshot validation.
- Resource and trade recognition can be incomplete or wrong. Missing readings must remain unknown and must not drive consequential actions.
- Icon recognition, general building status, and active versus paused construction queue recognition are not implemented as live observations.
- The learning queue and notebook retain material for review. They do not autonomously verify mechanics or train an improving game model.
- The decision review is deterministic and inspection-only. No mouse or keyboard control is implemented.
- Persistent state uses local JSON/JSONL files. A versioned database and migrations remain future work.
- Unit tests cover isolated parsing and state logic; there is not yet an OCR screenshot benchmark, GUI integration suite, or unattended gameplay test.

## Safety boundary

The current application is observation-only. It must not read or modify Ostriv process memory or alter save files. Before adding any input controls:

- Measure recognition quality on labeled screenshots from supported UI layouts and game versions.
- Keep confidence, source, and observation time with every state field. Treat uncertain or stale readings as unknown.
- Present proposed actions and their supporting evidence before execution.
- Start with short, reversible action batches and re-observe after each batch.
- Verify consequential results and stop when observations disagree with the plan.
- Provide an emergency stop and keep control disabled by default during staged testing.
- Test on a fresh or copied save and preserve the user's local data separately from application updates.

## Development phases

1. **Reliable observation:** Use the offline HUD screenshot benchmark in `ocr_benchmark.py` with representative, labeled screenshots; expand labeled coverage to trade and resource panels; measure field-level accuracy; handle resolution and layout variation.
2. **Structured town model:** Improve recognition of resources, alerts, workforce, buildings, and construction; store provenance, confidence, and freshness; add persistence migrations.
3. **Explainable planning:** Extend deterministic offline planning using validated observations and version-scoped knowledge. Test decisions by replaying known observations and expected outcomes.
4. **Safe control:** Add an isolated, disabled-by-default input layer with previews, short action batches, verification, and emergency stop. Begin with supervised tests on non-critical saves.
5. **Local learning:** Compare predicted and observed outcomes, retain local experience, and require evidence review before promoting shared mechanics.
6. **Updateable Windows release:** Keep offline operation and local data, then add signed versioned releases, backup, and rollback after local builds and packaged smoke tests are repeatable.

## Build workflow

Run `powershell -ExecutionPolicy Bypass -File .\local_build.ps1` from the repository root to install dependencies, compile Python files, run unit tests, and build the Windows application. Use `-SkipInstall` to reuse the existing virtual environment or `-TestsOnly` to skip packaging. The manual GitHub Actions workflow must use matching packaging flags so its artifact stays comparable to the locally verified build.



