#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.14"
# dependencies = [
#   "typer>=0.25.1",
#   "rich>=15.0.0",
# ]
# ///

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

console = Console()

_ADDR_FROM = 137
_ADDR_TO = 151

_IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/heic": ".heic",
    "image/gif": ".gif",
}


class Message(TypedDict):
    date: str
    contact: str | None
    direction: str
    sender: str | None
    receivers: list[str]
    message: str
    attachments: list[str]


def _timestamp(ms: str) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, tz=UTC).isoformat()


def _extract_text(mms_el: ET.Element) -> str:
    parts = [
        part.get("text", "")
        for part in mms_el.findall(".//part")
        if part.get("ct") == "text/plain" and part.get("text") not in (None, "", "null")
    ]
    return "\n".join(parts) if parts else "(attachment)"


def _extract_addrs(mms_el: ET.Element) -> tuple[str | None, list[str]]:
    sender: str | None = None
    receivers: list[str] = []
    for addr in mms_el.findall(".//addr"):
        kind = int(addr.get("type", "0"))
        number = addr.get("address") or ""
        if kind == _ADDR_FROM:
            sender = number
        elif kind == _ADDR_TO and number not in receivers:
            receivers.append(number)
    return sender, receivers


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


def _build_labels(my_number: str | None, them: list[str]) -> dict[str, str]:
    labels: dict[str, str] = {}
    if my_number:
        labels[my_number] = "me"
    for entry in them:
        number, sep, name = entry.partition("=")
        if not sep:
            console.print(f"[red]Error:[/] --them must be in +NUMBER=Name format, got: {entry!r}")
            raise typer.Exit(1)
        labels[number.strip()] = name.strip()
    return labels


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


def _write_json(
    records: list[Message],
    output: Path,
    *,
    threads: bool,
    pretty: bool,
) -> None:
    if threads:
        payload: dict | list = {}
        for r in records:
            key = r["contact"] or r["sender"] or "unknown"
            payload.setdefault(key, []).append(r)  # type: ignore[union-attr]
    else:
        payload = records  # type: ignore[assignment]

    output.write_text(
        json.dumps(payload, indent=2 if pretty else None, ensure_ascii=False),
        encoding="utf-8",
    )
    size_kb = output.stat().st_size / 1024
    console.print(f"[green]✓[/] Wrote {len(records)} messages → {output} ({size_kb:.1f} KB)")


def main(
    xml_file: Annotated[Path, typer.Argument(help="Path to SMS Backup & Restore XML file")],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Also write JSON to this file")
    ] = None,
    me: Annotated[
        str | None,
        typer.Option("--me", help="Your phone number (e.g. +15550001234) — labels it as 'me'"),
    ] = None,
    them: Annotated[
        list[str],
        typer.Option("--them", help="Label a number: +NUMBER=Name (repeatable)"),
    ] = [],
    threads: Annotated[
        bool, typer.Option("--threads", "-t", help="Group JSON output by conversation thread")
    ] = False,
    pretty: Annotated[
        bool, typer.Option("--pretty", "-p", help="Pretty-print JSON (larger file)")
    ] = False,
) -> None:
    """Parse an SMS Backup & Restore XML file.

    Always prints a summary table to the terminal. Pass -o to also
    write compact JSON suitable for feeding into an LLM.

    Label numbers for readability:

        sms-parse backup.xml --me +15550001234 --them +15550005678=Alice --them +15550009999=Bob
    """
    if not xml_file.exists():
        console.print(f"[red]Error:[/] File not found: {xml_file}")
        raise typer.Exit(1)

    try:
        tree = ET.parse(xml_file)
    except ET.ParseError as exc:
        console.print(f"[red]Error:[/] Invalid XML — {exc}")
        raise typer.Exit(1)

    root = tree.getroot()
    if root.tag != "smses":
        console.print(f"[red]Error:[/] Not an SMS Backup & Restore file (root tag: {root.tag!r})")
        raise typer.Exit(1)

    labels = _build_labels(me, them)
    attachments_dir = output.parent / f"{output.stem}_attachments" if output else None
    records = _parse_records(root, labels, attachments_dir)
    _print_table(records)

    if output:
        _write_json(records, output, threads=threads, pretty=pretty)


def cli() -> None:
    typer.run(main)


if __name__ == "__main__":
    cli()
