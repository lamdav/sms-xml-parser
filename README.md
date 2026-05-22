# sms-xml-parser

Converts [SMS Backup & Restore](https://synctech.com.au/sms-backup-restore/) XML exports into compact JSON — small enough to paste into an LLM context window.

## Usage

```bash
# Preview messages in a table
uv run sms-parse backup.xml --me +15550001234

# Label contacts by number (repeatable)
uv run sms-parse backup.xml --me +15550001234 --them +15550005678=Alice --them +15550009999=Bob

# Write JSON (flat list, chronological)
uv run sms-parse backup.xml --me +15550001234 -o messages.json

# Write JSON grouped by contact thread
uv run sms-parse backup.xml --me +15550001234 --threads -o messages.json

# Pretty-print for readability
uv run sms-parse backup.xml -o messages.json --pretty
```

`--my-number` labels your phone number as `"me"` in sender/receiver fields.

## Output shape

```json
[
  {
    "date": "2026-02-25T19:02:09+00:00",
    "contact": "Alice",
    "direction": "received",
    "sender": "+15550005678",
    "receivers": ["me"],
    "message": "Hey, just checking in!"
  }
]
```

Image-only MMS messages appear as `"message": "(attachment)"`.

## Setup

Requires Python 3.14+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --dev
pre-commit install
uv run pytest
```
