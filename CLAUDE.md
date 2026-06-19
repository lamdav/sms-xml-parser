# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
uv sync --dev          # install all deps (runtime + dev)
uv run sms-parse --help
uv run pytest          # all tests
uv run pytest tests/test_parse_sms.py::test_extract_text_plain  # single test
uv run ruff check .    # lint
uv run ruff format .   # format
pre-commit run --all-files  # run hooks manually
```

## Architecture

Everything lives in `parse_sms.py` — a single-module CLI with a clean separation between parsing logic and CLI/display concerns.

**Data flow:** XML file → `ET.parse` → `_parse_records` → `list[Message]` → `_print_table` (always) + `_write_json` (if `-o` given).

**`Message` TypedDict** is the central data shape passed between all stages. Fields: `date` (ISO 8601 UTC), `contact`, `direction` (`"sent"` | `"received"`), `sender`, `receivers`, `message`, `attachments` (relative paths to extracted MMS images).

**Attachment extraction** — MMS image parts (`ct` in `_IMAGE_EXTENSIONS`: jpeg/png/heic/gif) are base64-encoded inline in the XML's `<part data="...">` attribute. `_extract_attachments` only runs when `-o/--output` is given; it writes decoded images into a sibling `<output-stem>_attachments/` directory (created lazily, only once there's an image to write) and records each `Message.attachments` path relative to that directory's parent. Re-running on the same input overwrites those files with identical content (deterministic naming), but re-running with *different* input into the same `-o` can leave stale files behind from a prior run.

**MMS addr types** are numeric constants from the Android telephony DB: `137` = FROM (sender), `151` = TO (receiver). Type `130` is ignored (BCC/secondary). These are not an enum — the raw integers come directly from the XML `type` attribute.

**`"null"` sentinel** — the SMS Backup & Restore app serialises missing text as the literal string `"null"`, not a missing attribute. `_extract_text` explicitly filters this out and returns `"(attachment)"` for image-only MMS messages. Rich markup uses `[...]` syntax, so square brackets must not appear in display strings.

**Entry points:** `cli()` calls `typer.run(main)` — this is the `[project.scripts]` target (`sms-parse`). The `#!/usr/bin/env -S uv run` shebang + PEP 723 `# /// script` block allow running the file directly without the project venv, as a fallback.

## Tooling

- **Ruff** replaces both black (formatting) and isort (import sorting). Rules: `E`, `F`, `I`, `UP`. Line length 100.
- **Pre-commit** runs `ruff check --fix` then `ruff format` on every commit via `.pre-commit-config.yaml`.
- **hatchling** build backend with explicit `include = ["parse_sms.py"]` — required because hatchling expects a package directory by default and won't discover a single-module file.
