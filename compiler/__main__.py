"""Command line interface for offline document review and quotes."""
import argparse
import json
import sys
from pathlib import Path

from . import extract_text, import_document, load_contract, review_contract
from .rules import read_json


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m compiler")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("extract", "print plain text from PDF, DOCX or TXT"),
        ("import", "write an unreviewed JSON draft to a new file"),
        ("review", "list rules and validation errors"),
        ("quote", "evaluate a contract and scenario"),
    ]:
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("path", type=Path)
        if name == "import":
            cmd.add_argument("output", type=Path)
        if name == "quote":
            cmd.add_argument("scenario", type=Path)
            cmd.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "extract":
            print(extract_text(args.path))
        elif args.command == "import":
            draft = import_document(args.path)
            with args.output.open("x", encoding="utf-8") as out:
                json.dump(draft, out, indent=2, ensure_ascii=False)
                out.write("\n")
            print(f"{len(draft['clauses'])} blocks pending review in {args.output}")
        elif args.command == "review":
            review = review_contract(args.path)
            print(review.explain())
            return int(bool(review.errors))
        else:
            quote = load_contract(args.path).quote(read_json(args.scenario))
            if args.json:
                print(json.dumps({"total_p": quote.total_p, "lines": quote.lines}))
            else:
                print(quote.explain())
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
