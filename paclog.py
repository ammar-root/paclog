#!/usr/bin/env python3
"""paclog - read /var/log/pacman.log without opening a pager.

Answers the questions you actually ask after an update: what changed, which
packages change most often, and what happened recently.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

__version__ = "1.0.0"

DEFAULT_LOG = Path("/var/log/pacman.log")

LINE_RE = re.compile(r"^\[(?P<timestamp>[^\]]+)\]\s+\[(?P<section>[A-Z]+)\]\s+(?P<message>.*)$")
UPGRADE_RE = re.compile(r"^upgraded (?P<name>\S+) \((?P<old>\S+) -> (?P<new>\S+)\)$")
INSTALL_RE = re.compile(r"^installed (?P<name>\S+) \((?P<version>\S+)\)$")
REMOVE_RE = re.compile(r"^removed (?P<name>\S+) \((?P<version>\S+)\)$")
TRANSACTION_RE = re.compile(r"^transaction (started|completed)$")


@dataclass(frozen=True)
class Event:
    """One package change recorded in the log."""

    timestamp: datetime
    action: str  # upgraded | installed | removed
    name: str
    old_version: Optional[str] = None
    new_version: Optional[str] = None

    @property
    def version(self) -> str:
        return self.new_version or ""


def parse_timestamp(text: str) -> datetime:
    """Parse a pacman log timestamp such as 2024-05-01T10:22:31+0200."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z")


def parse_log(text: str) -> List[Event]:
    """Parse log text into package events, ignoring everything else."""
    events: List[Event] = []
    for raw in text.splitlines():
        match = LINE_RE.match(raw.strip())
        if not match or match.group("section") != "ALPM":
            continue
        message = match.group("message").strip()
        try:
            timestamp = parse_timestamp(match.group("timestamp"))
        except ValueError:
            continue

        upgraded = UPGRADE_RE.match(message)
        if upgraded:
            events.append(Event(timestamp, "upgraded", upgraded.group("name"),
                                upgraded.group("old"), upgraded.group("new")))
            continue
        installed = INSTALL_RE.match(message)
        if installed:
            events.append(Event(timestamp, "installed", installed.group("name"),
                                None, installed.group("version")))
            continue
        removed = REMOVE_RE.match(message)
        if removed:
            events.append(Event(timestamp, "removed", removed.group("name"),
                                removed.group("version"), None))
    return events


def filter_since(events: Iterable[Event], since: Optional[datetime]) -> List[Event]:
    """Keep events at or after *since*."""
    if since is None:
        return list(events)
    return [event for event in events if event.timestamp >= since]


def summarize(events: Sequence[Event]) -> Dict[str, object]:
    """Count events by action and give the log's time span."""
    counts = {"upgraded": 0, "installed": 0, "removed": 0}
    for event in events:
        counts[event.action] = counts.get(event.action, 0) + 1
    packages = {event.name for event in events}
    return {
        "events": len(events),
        "upgraded": counts["upgraded"],
        "installed": counts["installed"],
        "removed": counts["removed"],
        "unique_packages": len(packages),
        "first": events[0].timestamp.isoformat() if events else None,
        "last": events[-1].timestamp.isoformat() if events else None,
    }


def top_packages(events: Sequence[Event], limit: int = 10,
                 action: Optional[str] = None) -> List[Dict[str, object]]:
    """Return the packages with the most events, most active first."""
    counts: Dict[str, int] = {}
    for event in events:
        if action and event.action != action:
            continue
        counts[event.name] = counts.get(event.name, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [{"package": name, "count": count} for name, count in ordered[:limit]]


def recent(events: Sequence[Event], limit: int = 10) -> List[Event]:
    """Return the last *limit* events, newest last."""
    return list(events[-limit:]) if limit > 0 else []


def add_common_arguments(parser: argparse.ArgumentParser, suppress_defaults: bool = False) -> None:
    """Add the options every subcommand understands.

    With *suppress_defaults* the options only set a value when the user passes
    them, so flags given before the subcommand are not overwritten.
    """
    log_default = argparse.SUPPRESS if suppress_defaults else DEFAULT_LOG
    json_default = argparse.SUPPRESS if suppress_defaults else False
    since_default = argparse.SUPPRESS if suppress_defaults else None
    parser.add_argument("--log", type=Path, default=log_default,
                        help=f"log file to read (default: {DEFAULT_LOG})")
    parser.add_argument("--since", default=since_default,
                        help="only events on or after this date (YYYY-MM-DD)")
    parser.add_argument("--json", action="store_true", default=json_default,
                        help="print JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paclog",
        description="Summarize pacman's log: upgrades, installs and removals.",
    )
    add_common_arguments(parser)
    parser.add_argument("--version", action="version", version=f"paclog {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("summary", help="counts and the time span of the log")
    top = sub.add_parser("top", help="packages with the most changes")
    top.add_argument("--limit", type=int, default=10)
    top.add_argument("--action", choices=["upgraded", "installed", "removed"])
    last = sub.add_parser("recent", help="the most recent changes")
    last.add_argument("--limit", type=int, default=10)

    for subparser in sub.choices.values():
        add_common_arguments(subparser, suppress_defaults=True)
    return parser


def parse_since(text: Optional[str]) -> Optional[datetime]:
    """Parse a YYYY-MM-DD date into a timezone-aware datetime at midnight."""
    if not text:
        return None
    parsed = datetime.strptime(text, "%Y-%m-%d")
    return parsed.astimezone()


def format_event(event: Event) -> str:
    """Format one event as a single readable line."""
    stamp = event.timestamp.strftime("%Y-%m-%d %H:%M")
    if event.action == "upgraded":
        return f"{stamp}  upgraded   {event.name}  {event.old_version} -> {event.new_version}"
    if event.action == "installed":
        return f"{stamp}  installed  {event.name}  {event.new_version}"
    return f"{stamp}  removed    {event.name}  {event.old_version}"


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "summary"

    log_path: Path = args.log.expanduser()
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"paclog: cannot read {log_path}: {exc.strerror or exc}", file=sys.stderr)
        return 2

    try:
        since = parse_since(args.since)
    except ValueError:
        print("paclog: --since must look like 2024-05-01", file=sys.stderr)
        return 2

    events = filter_since(parse_log(text), since)

    if command == "summary":
        data = summarize(events)
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            print(f"events          {data['events']}")
            print(f"upgraded        {data['upgraded']}")
            print(f"installed       {data['installed']}")
            print(f"removed         {data['removed']}")
            print(f"unique packages {data['unique_packages']}")
            print(f"first           {data['first'] or '-'}")
            print(f"last            {data['last'] or '-'}")
        return 0

    if command == "top":
        rows = top_packages(events, limit=args.limit, action=args.action)
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                print(f"{row['count']:>5}  {row['package']}")
        return 0

    if command == "recent":
        rows = recent(events, limit=args.limit)
        if args.json:
            print(json.dumps([asdict(event) | {"timestamp": event.timestamp.isoformat()}
                              for event in rows], indent=2))
        else:
            for event in rows:
                print(format_event(event))
        return 0

    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
