# Attachment Extraction Design

## Problem

SMS Backup & Restore embeds MMS image attachments as base64 in the `data`
attribute of `<part>` elements within `<mms>` records. `parse_sms.py`
currently ignores this data entirely — `_extract_text` only looks at
`text/plain` parts and falls back to the placeholder string `"(attachment)"`
for everything else. There's no way to get the actual images out of an
exported XML file.

## Goal

Add the ability to decode and save these embedded images to disk as part of
the existing `sms-parse` CLI, with paths recorded against the messages they
belong to.

## Non-goals

- Non-image MMS parts (audio, video, vcards) are out of scope for this pass.
  `ct` values other than `image/*` continue to be ignored by extraction
  (text extraction behavior is unchanged).
- No new CLI flag — extraction is tied to `-o/--output` being passed (see
  below). A user who wants attachments without JSON output is not supported
  in this design.

## Design

### Data model

`Message` (TypedDict) gains one field:

```python
attachments: list[str]
```

A list of paths (relative to the JSON output file's directory) to the
extracted image files for that message. Empty list when no images were
found, or when `-o` was not passed (extraction doesn't run at all in that
case).

### Extraction

New module-level mapping:

```python
_IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/heic": ".heic",
    "image/gif": ".gif",
}
```

New function:

```python
def _extract_attachments(
    mms_el: ET.Element,
    date: str,
    out_dir: Path,
    counter: itertools.count,
) -> list[str]:
```

For each `<part>` under `mms_el` where `ct` is a key in `_IMAGE_EXTENSIONS`
and `data` is not in `(None, "", "null")`:

1. Base64-decode `data`. If decoding fails, print a warning via `console`
   (`[yellow]Warning:[/] ...`) identifying the message date and skip that
   part — do not raise.
2. Lazily create `out_dir` (`out_dir.mkdir(parents=True, exist_ok=True)`) on
   the first successful write only — a pure-text export should not produce
   an empty attachments folder.
3. Filename: `f"{date_for_filename}_{next(counter)}{ext}"` where
   `date_for_filename` is the message's ISO date with `:` replaced by `-`
   (filesystem-safe across platforms). The counter is a single
   `itertools.count()` shared across the whole parse run, guaranteeing
   uniqueness even when multiple images share the same message/timestamp.
4. Write the decoded bytes to `out_dir / filename`.
5. Return the path as a string relative to `out_dir.parent` (i.e. including
   the attachments folder name), so it reads naturally relative to the JSON
   file that sits next to that folder.

### Wiring into the existing flow

`_parse_records` gains an `attachments_dir: Path | None` parameter, threaded
through from `main()`. For each `mms`, it calls `_extract_attachments(...)`
when `attachments_dir is not None`, else sets `attachments=[]`.

In `main()`:

```python
attachments_dir = output.parent / f"{output.stem}_attachments" if output else None
```

This directory is only ever created (per the lazy-mkdir rule above) if an
image is actually found — so running without `-o` does no extraction, and
running with `-o` on a text-only export creates no extra folder.

### Display

`_print_table` gains a column "📎" (header, centered) showing the count of
attachments for a message, or blank when 0. Placed after "Sender" and
before "Message" so it doesn't disrupt the existing message-text column's
prominence.

### JSON output

`_write_json` requires no changes — `attachments` is already part of the
`Message` dict and serializes automatically. Paths are relative strings as
described above, so the JSON file and the `_attachments` folder remain
portable together if moved as a pair.

### Error handling

- Invalid base64 in a single part: caught, warned, skipped — does not abort
  the run.
- Unknown/unsupported image content-types are silently ignored (consistent
  with how `_extract_text` already ignores non-text parts it doesn't
  recognize).

## Testing

New tests in `tests/test_parse_sms.py`:

1. A message with one valid base64-encoded `image/jpeg` part → file is
   written with `.jpg` extension, correct decoded bytes, and `attachments`
   contains its relative path.
2. A message with two image parts → two distinct filenames (counter-based
   uniqueness), both decode correctly.
3. A part with `data="null"` or missing `data` → skipped, no file written.
4. A part with corrupt (non-base64) `data` → skipped with a warning, run
   does not raise.
5. Parsing without `-o` (`attachments_dir=None`) → every message's
   `attachments` is `[]`, no directory created.
6. A text-only export with `-o` passed → no `_attachments` directory is
   created on disk (lazy-mkdir behavior).
