"""Command-line interface: scan, scaffold, ci, rules, explain."""
from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from . import __version__
from .ci import DEFAULT_PIP, write_workflow
from .reports import WRITERS, to_text
from .rules import RULES, RULES_BY_ID, SEVERITIES
from .scaffold import ARCHES, generate
from .scanner import Scanner

EXIT_OK, EXIT_FINDINGS, EXIT_USAGE = 0, 1, 2


def _emit(text: str, out: Optional[str]) -> None:
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")
        print("wrote %s" % out, file=sys.stderr)
    else:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")


def _scanner(args) -> Scanner:
    rules = RULES
    if getattr(args, "only", None):
        wanted = {r.strip().upper() for r in args.only.split(",")}
        rules = [r for r in RULES if r.id in wanted]
    if getattr(args, "disable", None):
        drop = {r.strip().upper() for r in args.disable.split(",")}
        rules = [r for r in rules if r.id not in drop]
    return Scanner(rules=rules, include_guarded=not args.hide_guarded, min_severity=args.min_severity,
                   excludes=args.exclude or ())


def cmd_scan(args) -> int:
    if not os.path.exists(args.path):
        print("error: %s does not exist" % args.path, file=sys.stderr)
        return EXIT_USAGE
    res = _scanner(args).scan(args.path)
    if args.format == "text":
        text = to_text(res, color=False if args.output or args.no_color else None, verbose=args.verbose)
    else:
        text = WRITERS[args.format](res)
    _emit(text, args.output)
    if args.fail_on == "never":
        return EXIT_OK
    limit = SEVERITIES.index(args.fail_on)
    return EXIT_FINDINGS if any(SEVERITIES.index(f.severity) <= limit for f in res.findings) else EXIT_OK


def cmd_scaffold(args) -> int:
    scan = Scanner().scan(args.scan) if args.scan else None
    files = generate(args.path, out=args.out, name=args.name, sources=args.sources or (),
                     arches=[a.strip() for a in args.arch.split(",")], scan=scan,
                     extra_libs=[l.strip() for l in (args.libs or "").split(",") if l.strip()],
                     make_tree=not args.no_make, force=not args.keep)
    root = os.path.abspath(args.out or os.path.join(args.path, "qnx"))
    print("QNX 8.0 scaffold written to %s" % root)
    for f in files:
        print("  + %s" % os.path.relpath(f, os.path.abspath(args.path)))
    print("\nNext: source <qnx800>/qnxsdp-env.sh && %s"
          % os.path.relpath(os.path.join(root, "scripts", "build-qnx.sh"), os.getcwd()))
    return EXIT_OK


def cmd_ci(args) -> int:
    out = write_workflow(args.project, path=args.path, fail_on=args.fail_on, pip_spec=args.pip_spec,
                         out=args.output)
    print("wrote %s" % out)
    return EXIT_OK


def cmd_rules(args) -> int:
    if args.format == "md":
        lines = ["| ID | Severity | Linux construct | QNX 8.0 equivalent | Verified |", "|---|---|---|---|---|"]
        for r in RULES:
            lines.append("| %s | %s | %s | %s | [%s](%s) |" % (r.id, r.severity, r.title,
                                                          r.qnx.replace("|", "\\|"), r.verified, r.help_uri))
        _emit("\n".join(lines), args.output)
    else:
        for r in RULES:
            print("%s  %-7s  %s" % (r.id, r.severity, r.title))
    return EXIT_OK


def cmd_explain(args) -> int:
    r = RULES_BY_ID.get(args.rule.upper())
    if not r:
        print("unknown rule %s" % args.rule, file=sys.stderr)
        return EXIT_USAGE
    print("%s  %s  [%s, %s]" % (r.id, r.title, r.severity, r.category))
    print("\nQNX 8.0 equivalent:\n  %s" % r.qnx)
    if r.apis:
        print("\nAPIs: " + ", ".join(r.apis))
    if r.libs:
        print("Link: " + " ".join("-l " + l for l in r.libs))
    print("\nDocs:")
    for d in r.docs:
        print("  " + d)
    print("\nMapping verified: %s" % r.verified)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qnx-port-doctor",
                                description="Find Linux-only code and scaffold a QNX OS 8.0 build.")
    p.add_argument("--version", action="version", version="qnx-port-doctor %s (target QNX SDP 8.0)" % __version__)
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("scan", help="scan a C/C++ codebase for Linux-only APIs")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("-f", "--format", choices=sorted(WRITERS), default="text")
    s.add_argument("-o", "--output", help="write the report to a file")
    s.add_argument("--fail-on", choices=["error", "warning", "info", "never"], default="error",
                   help="exit 1 if a finding at or above this severity exists (default: error)")
    s.add_argument("--min-severity", choices=list(SEVERITIES), default="info")
    s.add_argument("--exclude", action="append", help="glob to skip (repeatable)")
    s.add_argument("--only", help="comma-separated rule IDs to run")
    s.add_argument("--disable", help="comma-separated rule IDs to skip")
    s.add_argument("--hide-guarded", action="store_true", help="drop findings already inside #ifdef __linux__")
    s.add_argument("--no-color", action="store_true")
    s.add_argument("-v", "--verbose", action="store_true", help="repeat the QNX advice on every finding")
    s.set_defaults(func=cmd_scan)

    g = sub.add_parser("scaffold", help="generate QNX 8.0 CMake toolchains + recursive make tree")
    g.add_argument("path", nargs="?", default=".", help="project root")
    g.add_argument("--out", help="output directory (default: <path>/qnx)")
    g.add_argument("--name", help="binary name (default: project dir name)")
    g.add_argument("--sources", nargs="+", help="sources (relative to path) for a generated CMakeLists.txt")
    g.add_argument("--arch", default="aarch64le,x86_64", help="comma list of: %s" % ", ".join(ARCHES))
    g.add_argument("--scan", metavar="DIR", help="scan DIR first: adds needed QNX libs + PORTING_TODO.md")
    g.add_argument("--libs", help="extra QNX libs, comma-separated (e.g. slog2)")
    g.add_argument("--no-make", action="store_true", help="skip the QNX recursive make tree")
    g.add_argument("--keep", action="store_true", help="do not overwrite existing files")
    g.set_defaults(func=cmd_scaffold)

    c = sub.add_parser("ci", help="write a GitHub Actions workflow (SARIF upload + gate)")
    c.add_argument("project", nargs="?", default=".")
    c.add_argument("--path", default=".", help="path to scan inside the repo")
    c.add_argument("--fail-on", choices=["error", "warning"], default="error")
    c.add_argument("--pip-spec", default=DEFAULT_PIP)
    c.add_argument("-o", "--output")
    c.set_defaults(func=cmd_ci)

    r = sub.add_parser("rules", help="list the rule database")
    r.add_argument("-f", "--format", choices=["text", "md"], default="text")
    r.add_argument("-o", "--output")
    r.set_defaults(func=cmd_rules)

    e = sub.add_parser("explain", help="show the QNX 8.0 equivalent for one rule")
    e.add_argument("rule")
    e.set_defaults(func=cmd_explain)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return EXIT_USAGE
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
