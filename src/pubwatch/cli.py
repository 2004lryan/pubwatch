"""Command line: ``pubwatch check`` and ``pubwatch find``."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from typing import Optional, Sequence

from . import __version__
from .core import State, collect, load_config
from .openalex import Client, OpenAlexError
from .render import as_json, markdown, rss


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pubwatch", description="Track new publications by chosen researchers via OpenAlex.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="list new works by the people in the config")
    check.add_argument("-c", "--config", default="pubwatch.toml", help="config file (default: pubwatch.toml)")
    check.add_argument(
        "--state", help="JSON file remembering reported works (default: <config>.state.json); 'none' to disable"
    )
    check.add_argument("--all", action="store_true", help="list every work in the window, not only new ones")
    check.add_argument("--format", choices=["md", "rss", "json"], default="md")
    check.add_argument("-o", "--output", help="write here instead of standard output")
    check.add_argument("--lookback", type=int, help="days of publication dates to look back (default from config)")
    check.add_argument("--dry-run", action="store_true", help="do not update the state file")

    find = sub.add_parser("find", help="look up a researcher's OpenAlex author id")
    find.add_argument("name", help="name to search for")
    find.add_argument("-n", type=int, default=8, help="number of candidates")
    return p


def _write(text: str, output: Optional[str]) -> None:
    if output:
        tmp = f"{output}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, output)
    else:
        sys.stdout.write(text)


def run_check(args, client: Optional[Client] = None, today: Optional[dt.date] = None) -> int:
    config = load_config(args.config)
    if args.lookback:
        config.lookback_days = args.lookback
    state_path = args.state or os.path.splitext(args.config)[0] + ".state.json"
    state = State(None if state_path == "none" else state_path)
    works = collect(config, client, today)
    shown = works if args.all else [w for w in works if state.is_new(w)]
    if args.format == "md":
        text = markdown(shown, config.title)
    elif args.format == "json":
        text = as_json(shown)
    else:
        text = rss(shown, config.title, config.link, dt.datetime.now(dt.timezone.utc))
    _write(text, args.output)
    if not args.dry_run:
        state.mark(works, today)
        state.save()
    print(f"pubwatch: {len(works)} work(s) in the window, {len(shown)} listed", file=sys.stderr)
    return 0


def run_find(args, client: Optional[Client] = None) -> int:
    client = client or Client()
    candidates = client.search_authors(args.name, args.n)
    if not candidates:
        print(f"No OpenAlex author matches {args.name!r}.", file=sys.stderr)
        return 1
    for a in candidates:
        ident = a["id"].rsplit("/", 1)[-1]
        places = "; ".join(i.get("display_name", "") for i in (a.get("last_known_institutions") or [])) or "-"
        topics = ", ".join(t.get("display_name", "") for t in (a.get("topics") or [])[:3]) or "-"
        orcid = (a.get("orcid") or "").rsplit("/", 1)[-1] or "-"
        print(f"{ident}  {a.get('display_name')}  works={a.get('works_count', 0)}  orcid={orcid}")
        print(f"    {places}")
        print(f"    topics: {topics}")
    best = candidates[0]
    print("\nAdd to pubwatch.toml (merge ids that belong to the same person):\n")
    print("[[person]]")
    print(f'name = "{best.get("display_name")}"')
    print(f'openalex = ["{best["id"].rsplit("/", 1)[-1]}"]')
    return 0


def _utf8_output() -> None:
    # Output is UTF-8 everywhere (the RSS feed declares it); a redirected stream on Windows would otherwise
    # use the ANSI code page and fail on names such as "Zimoń".
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8")


def main(
    argv: Optional[Sequence[str]] = None, client: Optional[Client] = None, today: Optional[dt.date] = None
) -> int:
    args = build_parser().parse_args(argv)
    _utf8_output()
    try:
        if args.command == "check":
            return run_check(args, client, today)
        return run_find(args, client)
    except (OpenAlexError, ValueError, FileNotFoundError) as exc:
        print(f"pubwatch: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
