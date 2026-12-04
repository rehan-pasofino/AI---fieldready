# Directives

Layer 1 of the 3-layer architecture (see root `CLAUDE.md`).

Each directive is a Markdown SOP describing one workflow: objective, inputs,
which `execution/` scripts to run, expected outputs, and known edge cases
(API limits, timing constraints, common errors).

Directives are living documents — update them as constraints are discovered.
Do not create or overwrite directives without asking unless explicitly instructed.

No directives exist yet; they will be added as workflows are built
(e.g. `process_meeting.md`, `ingest_document.md`, `generate_proposal.md`).
