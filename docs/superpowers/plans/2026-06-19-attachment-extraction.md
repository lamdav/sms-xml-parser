# Attachment Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Decode base64-embedded MMS image parts from SMS Backup & Restore XML and save them to disk, with their paths recorded on the `Message` records they belong to.

**Architecture:** A new pure function `_extract_attachments` decodes and writes image parts for a single `<mms>` element, given a shared `itertools.count()` for filename uniqueness across the whole run. `_parse_records` threads an optional `attachments_dir` through and calls it per message. `main()` derives `attachments_dir` from `-o/--output` (sibling `<stem>_attachments/` folder) — extraction only happens when `-o` is passed. `_print_table` gains a count column.

**Tech Stack:** Python stdlib `base64`, `itertools`, existing `parse_sms.py` module (typer, rich, ElementTree). Spec: `docs/superpowers/specs/2026-06-19-attachment-extraction-design.md`.

---

### Task 1: `_extract_attachments` happy path

**Files:**
- Modify: `parse_sms.py` (imports near line 10-13, constants near line 23-24, new function after `_extract_addrs`, currently ending line 59)
- Modify: `tests/test_parse_sms.py` (imports line 1-3, `make_mms` fixture lines 6-32)

- [ ] **Step 1: Write the failing test**

First, extend the `make_mms` fixture to support image parts (a part with `data` instead of `text`). Replace the fixture in `tests/test_parse_sms.py`:

```python
import base64
import itertools
import xml.etree.ElementTree as ET

from parse_sms import (
    _build_labels,
    _extract_addrs,
    _extract_attachments,
    _extract_text,
    _parse_records,
    _timestamp,
)


def make_mms(
    *,
    date: str = "1000000000000",
    msg_box: str = "1",
    contact_name: str = "Alice",
    address: str = "+15550001111",
    parts: list[tuple[str, str]] = (),  # (ct, text)
    image_parts: list[tuple[str, str]] = (),  # (ct, base64 data)
    addrs: list[tuple[str, int]] = (),  # (address, type)
) -> ET.Element:
    el = ET.Element(
        "mms",
        attrib={
            "date": date,
            "msg_box": msg_box,
            "contact_name": contact_name,
            "address": address,
        },
    )
    parts_el = ET.SubElement(el, "parts")
    for ct, text in parts:
        ET.SubElement(parts_el, "part", attrib={"ct": ct, "text": text})
    for ct, data in image_parts:
        ET.SubElement(parts_el, "part", attrib={"ct": ct, "data": data})

    addrs_el = ET.SubElement(el, "addrs")
    for addr, kind in addrs:
        ET.SubElement(addrs_el, "addr", attrib={"address": addr, "type": str(kind)})

    return el
```

Then add this test at the end of the file:

```python
# --- _extract_attachments ---


def test_extract_attachments_writes_image(tmp_path):
    raw = b"fake-jpeg-bytes"
    encoded = base64.b64encode(raw).decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded)])
    out_dir = tmp_path / "out_attachments"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert len(paths) == 1
    saved = tmp_path / paths[0]
    assert saved.read_bytes() == raw
    assert saved.suffix == ".jpg"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_parse_sms.py::test_extract_attachments_writes_image -v`
Expected: FAIL with `ImportError: cannot import name '_extract_attachments'`

- [ ] **Step 3: Write minimal implementation**

In `parse_sms.py`, update the imports (currently lines 10-19):

```python
import base64
import itertools
import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, TypedDict

import typer
from rich import box
from rich.console import Console
from rich.table import Table
```

Add the extension map after `_ADDR_TO` (currently lines 23-24):

```python
_ADDR_FROM = 137
_ADDR_TO = 151

_IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/heic": ".heic",
    "image/gif": ".gif",
}
```

Add the new function directly after `_extract_addrs` (which currently ends at line 59, just before `_build_labels`):

```python
def _extract_attachments(
    mms_el: ET.Element,
    date: str,
    out_dir: Path,
    counter: itertools.count,
) -> list[str]:
    paths: list[str] = []
    date_for_filename = date.replace(":", "-")
    for part in mms_el.findall(".//part"):
        ext = _IMAGE_EXTENSIONS.get(part.get("ct") or "")
        if ext is None:
            continue
        data = part.get("data")
        if data in (None, "", "null"):
            continue
        try:
            decoded = base64.b64decode(data, validate=True)
        except ValueError:
            console.print(f"[yellow]Warning:[/] Could not decode attachment for message at {date}")
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{date_for_filename}_{next(counter)}{ext}"
        (out_dir / filename).write_bytes(decoded)
        paths.append(f"{out_dir.name}/{filename}")
    return paths
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_parse_sms.py::test_extract_attachments_writes_image -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add parse_sms.py tests/test_parse_sms.py
git commit -m "feat: add _extract_attachments for decoding MMS image parts"
```

---

### Task 2: `_extract_attachments` edge cases

**Files:**
- Test: `tests/test_parse_sms.py` (append after the test from Task 1)

No production code changes expected — these tests should pass against Task 1's implementation. If any fail, fix `_extract_attachments` in `parse_sms.py` (added in Task 1) to satisfy them.

- [ ] **Step 1: Write the failing tests**

```python
def test_extract_attachments_multiple_images_distinct_names(tmp_path):
    encoded1 = base64.b64encode(b"one").decode()
    encoded2 = base64.b64encode(b"two").decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded1), ("image/heic", encoded2)])
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert len(paths) == 2
    assert paths[0] != paths[1]
    assert paths[0].endswith(".jpg")
    assert paths[1].endswith(".heic")


def test_extract_attachments_skips_null_data(tmp_path):
    mms = make_mms(image_parts=[("image/jpeg", "null")])
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert paths == []
    assert not out_dir.exists()


def test_extract_attachments_skips_missing_data(tmp_path):
    mms = make_mms()
    parts_el = mms.find("parts")
    ET.SubElement(parts_el, "part", attrib={"ct": "image/jpeg"})
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert paths == []
    assert not out_dir.exists()


def test_extract_attachments_skips_invalid_base64(tmp_path):
    mms = make_mms(image_parts=[("image/jpeg", "not-valid-base64!!!")])
    out_dir = tmp_path / "attach"

    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir, itertools.count())

    assert paths == []
    assert not out_dir.exists()


def test_extract_attachments_skips_non_image_parts():
    mms = make_mms(parts=[("text/plain", "Hello")])
    out_dir_marker = Path("/tmp/should-not-be-created-by-this-test")
    paths = _extract_attachments(mms, "2026-02-27T16:23:03+00:00", out_dir_marker, itertools.count())

    assert paths == []
    assert not out_dir_marker.exists()
```

Add `from pathlib import Path` to the test file's imports (needed for the last test).

- [ ] **Step 2: Run tests to verify they fail or pass**

Run: `uv run pytest tests/test_parse_sms.py -k extract_attachments -v`
Expected: All 6 tests (this task's 5 plus Task 1's 1) PASS, since Task 1's implementation already handles these cases. If any FAIL, inspect the failure and adjust `_extract_attachments` in `parse_sms.py` until it does — do not change the tests to match broken behavior.

- [ ] **Step 3: Run full test suite**

Run: `uv run pytest -v`
Expected: All tests PASS

- [ ] **Step 4: Commit**

```bash
git add tests/test_parse_sms.py
git commit -m "test: cover _extract_attachments edge cases"
```

---

### Task 3: Wire attachments into `_parse_records` and `Message`

**Files:**
- Modify: `parse_sms.py` (`Message` TypedDict lines 27-33, `_parse_records` lines 75-94)
- Test: `tests/test_parse_sms.py` (append new tests)

- [ ] **Step 1: Write the failing tests**

```python
# --- _parse_records attachments ---


def test_parse_records_no_attachments_dir_returns_empty_list():
    encoded = base64.b64encode(b"x").decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded)])

    records = _parse_records(make_root(mms), {})

    assert records[0]["attachments"] == []


def test_parse_records_with_attachments_dir_populates_attachments(tmp_path):
    encoded = base64.b64encode(b"img-bytes").decode()
    mms = make_mms(image_parts=[("image/jpeg", encoded)])
    out_dir = tmp_path / "attachments"

    records = _parse_records(make_root(mms), {}, out_dir)

    assert len(records[0]["attachments"]) == 1
    assert (tmp_path / records[0]["attachments"][0]).read_bytes() == b"img-bytes"


def test_parse_records_no_images_does_not_create_dir(tmp_path):
    mms = make_mms(parts=[("text/plain", "hello")])
    out_dir = tmp_path / "attachments"

    _parse_records(make_root(mms), {}, out_dir)

    assert not out_dir.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_parse_sms.py::test_parse_records_no_attachments_dir_returns_empty_list tests/test_parse_sms.py::test_parse_records_with_attachments_dir_populates_attachments tests/test_parse_sms.py::test_parse_records_no_images_does_not_create_dir -v`
Expected: FAIL with `KeyError: 'attachments'` (first test) since `_parse_records` doesn't set that key yet, and `TypeError: _parse_records() takes 2 positional arguments but 3 were given` (second/third tests) since the function doesn't accept `attachments_dir` yet.

- [ ] **Step 3: Write minimal implementation**

Update the `Message` TypedDict (currently lines 27-33):

```python
class Message(TypedDict):
    date: str
    contact: str | None
    direction: str
    sender: str | None
    receivers: list[str]
    message: str
    attachments: list[str]
```

Update `_parse_records` (currently lines 75-94):

```python
def _parse_records(
    root: ET.Element,
    labels: dict[str, str],
    attachments_dir: Path | None = None,
) -> list[Message]:
    records: list[Message] = []
    counter = itertools.count()
    for mms in root.findall("mms"):
        sender, receivers = _extract_addrs(mms)
        if labels:
            sender = labels.get(sender, sender) if sender else sender
            receivers = [labels.get(r, r) for r in receivers]

        date = _timestamp(mms.get("date", "0"))
        attachments = (
            _extract_attachments(mms, date, attachments_dir, counter)
            if attachments_dir is not None
            else []
        )

        records.append(
            Message(
                date=date,
                contact=mms.get("contact_name") or mms.get("address"),
                direction="sent" if mms.get("msg_box") == "2" else "received",
                sender=sender,
                receivers=receivers,
                message=_extract_text(mms),
                attachments=attachments,
            )
        )
    records.sort(key=lambda r: r["date"])
    return records
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_parse_sms.py::test_parse_records_no_attachments_dir_returns_empty_list tests/test_parse_sms.py::test_parse_records_with_attachments_dir_populates_attachments tests/test_parse_sms.py::test_parse_records_no_images_does_not_create_dir -v`
Expected: PASS

- [ ] **Step 5: Run full test suite**

Run: `uv run pytest -v`
Expected: All tests PASS (existing `_parse_records` tests still call it with 2 positional args, which still works since `attachments_dir` defaults to `None`)

- [ ] **Step 6: Commit**

```bash
git add parse_sms.py tests/test_parse_sms.py
git commit -m "feat: thread attachment extraction through _parse_records"
```

---

### Task 4: Wire into `main()` and `_print_table`

**Files:**
- Modify: `parse_sms.py` (`_print_table` lines 97-114, `main` lines 140-189)

No new automated tests in this task — `main()` and `_print_table` aren't unit-tested elsewhere in this codebase (they're console/CLI glue). Verification is manual in Step 3.

- [ ] **Step 1: Update `_print_table`**

Replace the function (currently lines 97-114):

```python
def _print_table(records: list[Message]) -> None:
    table = Table(box=box.ROUNDED, show_lines=True, highlight=True)
    table.add_column("Date", style="dim", no_wrap=True)
    table.add_column("Contact", style="cyan")
    table.add_column("Dir", justify="center")
    table.add_column("Sender", style="green")
    table.add_column("📎", justify="center")
    table.add_column("Message")

    for r in records:
        date = r["date"][:16].replace("T", " ")
        direction = "[bold blue]→[/]" if r["direction"] == "sent" else "[bold yellow]←[/]"
        msg = r["message"]
        if len(msg) > 80:
            msg = msg[:77] + "…"
        attach_count = len(r["attachments"])
        table.add_row(
            date,
            r["contact"] or "",
            direction,
            r["sender"] or "",
            str(attach_count) if attach_count else "",
            msg,
        )

    console.print(table)
    console.print(f"[dim]{len(records)} messages total[/]")
```

- [ ] **Step 2: Update `main()`**

In `main()` (currently lines 140-189), after the existing `labels = _build_labels(me, them)` line and before `records = _parse_records(root, labels)`, change to:

```python
    labels = _build_labels(me, them)
    attachments_dir = output.parent / f"{output.stem}_attachments" if output else None
    records = _parse_records(root, labels, attachments_dir)
    _print_table(records)
```

- [ ] **Step 3: Manual verification against the real export**

Run:

```bash
uv run sms-parse ~/Downloads/sms-20260607002439.xml -o /tmp/sms-out.json --pretty
```

Expected:
- Table prints with a new "📎" column; some rows show a count (this file has 21 image parts across its `<mms>` records)
- `/tmp/sms-out.json` exists and `/tmp/sms-out_attachments/` directory was created containing `.jpg`/`.heic` files
- Spot-check: `open /tmp/sms-out_attachments/<some-file>.jpg` opens a valid image (not corrupted)
- `jq '.[] | select(.attachments != []) | .attachments' /tmp/sms-out.json` shows non-empty path lists matching files in the attachments directory

- [ ] **Step 4: Run full test suite and lint**

Run: `uv run pytest -v && uv run ruff check . && uv run ruff format --check .`
Expected: All PASS, no lint errors

- [ ] **Step 5: Commit**

```bash
git add parse_sms.py
git commit -m "feat: extract MMS image attachments alongside JSON output"
```

---

### Task 5: Final review

- [ ] **Step 1: Re-run the full suite one more time**

Run: `uv run pytest -v`
Expected: All tests PASS

- [ ] **Step 2: Confirm pre-commit hooks are clean**

Run: `pre-commit run --all-files`
Expected: All hooks pass (ruff check --fix, ruff format already applied across the session's commits)

- [ ] **Step 3: Review the diff against the spec**

Run: `git log --oneline -6` and `git diff main~5 -- parse_sms.py` (adjust range to cover this feature's commits)

Confirm every item in `docs/superpowers/specs/2026-06-19-attachment-extraction-design.md` is implemented: `_IMAGE_EXTENSIONS`, lazy directory creation, counter-based unique filenames, relative JSON paths, table column, error handling on bad base64, and that extraction is gated on `-o` being passed.
