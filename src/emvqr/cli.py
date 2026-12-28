"""Command line: ``emvqr parse`` and ``emvqr validate``."""

from __future__ import annotations

import argparse
import json
import sys

from .core import QRParseError, parse, validate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="emvqr", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("parse", "print the fields as JSON"),
        ("validate", "check structure, required fields and CRC"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("payload", help="QR text, or - to read it from standard input")
    args = parser.parse_args(argv)
    raw = sys.stdin.read().rstrip("\r\n") if args.payload == "-" else args.payload

    if args.command == "validate":
        issues = validate(raw)
        for issue in issues:
            print(f"{issue.code}: {issue.message}", file=sys.stderr)
        if not issues:
            print("valid")
        return 1 if issues else 0

    try:
        payload = parse(raw)
    except QRParseError as error:
        print(f"malformed: {error}", file=sys.stderr)
        return 1
    result = [
        {"id": f.id, "name": f.name, "value": f.value}
        | ({"children": {c.id: c.value for c in f.children}} if f.children else {})
        for f in payload.fields
    ]
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
