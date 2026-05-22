#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.14"
# dependencies = [
#   "typer>=0.25.1",
#   "rich>=15.0.0",
# ]
# ///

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


class Message(TypedDict):
    date: str
    contact: str | None
    direction: str
    sender: str | None
    receivers: list[str]
    message: str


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


def _parse_records(root: ET.Element, my_number: str | None) -> list[Message]:
    records: list[Message] = []
    for mms in root.findall("mms"):
        sender, receivers = _extract_addrs(mms)
        if my_number:
            if sender == my_number:
                sender = "me"
            receivers = ["me" if r == my_number else r for r in receivers]

        records.append(
            Message(
                date=_timestamp(mms.get("date", "0")),
                contact=mms.get("contact_name") or mms.get("address"),
                direction="sent" if mms.get("msg_box") == "2" else "received",
                sender=sender,
                receivers=receivers,
                message=_extract_text(mms),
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
    table.add_column("Message")

    for r in records:
        date = r["date"][:16].replace("T", " ")
        direction = "[bold blue]→[/]" if r["direction"] == "sent" else "[bold yellow]←[/]"
        msg = r["message"]
        if len(msg) > 80:
            msg = msg[:77] + "…"
        table.add_row(date, r["contact"] or "", direction, r["sender"] or "", msg)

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
    my_number: Annotated[
        str | None,
        typer.Option(
            "--my-number", "-n", help="Your phone number (e.g. +15550001234) — labels it as 'me'"
        ),
    ] = None,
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

    records = _parse_records(root, my_number)
    _print_table(records)

    if output:
        _write_json(records, output, threads=threads, pretty=pretty)


def cli() -> None:
    typer.run(main)


if __name__ == "__main__":
    cli()
